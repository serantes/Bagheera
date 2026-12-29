"""
FAISS Similar Search Worker Module for Bagheera.

This module provides the FAISSSimilarSearchWorker, a QThread-based worker that
finds images visually similar to a target image. The worker maintains a
persistent SQLite cache of MediaPipe image embeddings, builds an in-memory
FAISS inner-product index (using an NVIDIA GPU when available) and emits the
matching results ordered by descending similarity.

Classes:
    FAISSSimilarSearchWorker: Background worker for the similar-image search.
"""
import hashlib
import os
import sqlite3
import logging
import math
import threading
import time
import numpy as np
import faiss
import PIL.Image
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage
from .constants import (APP_CONFIG, MODELS_DIR, IMAGE_EXTENSIONS,
                        DUPLICATE_AI_TOPK_DEFAULT, SCANNER_SETTINGS_DEFAULTS,
                        FAISS_EMBEDDINGS_DB_PATH)
from .imagelibrary import iter_library_images_background, parse_folder_list
from .embeddingcache import ensure_generation_table, is_encodable
from .i18n import i18nc
from .modeldownload import (ModelOperationCancelled, download_model,
                            model_is_valid_cancellable)
from .utils import AbandonableWorker, call_abandonable, check_paths, stop_thread

logger = logging.getLogger(__name__)

MODEL_URL = "https://storage.googleapis.com/mediapipe-models/image_embedder/" \
            "mobilenet_v3_small/float32/1/mobilenet_v3_small.tflite"
MODEL_SHA256 = "bbbb4c51a55a53905af1daec995ca1aae355046f8839bb8c9f5ce9271394bc40"
MODEL_PATH = os.path.join(MODELS_DIR, "mobilenet_v3_small.tflite")
DB_PATH = FAISS_EMBEDDINGS_DB_PATH

# MediaPipe MobileNet V3 Small embedding dimension.
_EMBEDDING_DIM = 1024
# Seconds between two progress reports of the similar-image search.
_PROGRESS_INTERVAL = 0.05
# FAISS GPU k-selection limit for CUDA execution.
_GPU_MAX_K = 2048


class _EmbeddingDatabaseCancelled(Exception):
    """A cancellable embedding database operation was stopped."""


def _run_embedding_sql(conn, operation, is_running_callback, rollback=False):
    """Retry SQLite lock contention without losing cancellation or errors."""
    deadline = time.monotonic() + 5.0
    while True:
        if is_running_callback is not None and not is_running_callback():
            if rollback:
                conn.rollback()
            raise _EmbeddingDatabaseCancelled()
        try:
            return operation()
        except sqlite3.OperationalError as error:
            if rollback:
                conn.rollback()
            code = getattr(error, "sqlite_errorcode", None)
            code = code & 0xff if code is not None else None
            if (is_running_callback is not None and not is_running_callback()
                    and code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED,
                                 sqlite3.SQLITE_INTERRUPT)):
                raise _EmbeddingDatabaseCancelled() from error
            if (is_running_callback is None or
                    code not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) or
                    time.monotonic() >= deadline):
                raise
            time.sleep(0.05)
        except BaseException:
            if rollback:
                conn.rollback()
            raise


def _download_model_if_needed(download_callback=None, should_stop=None):
    """
    Downloads the MediaPipe embedder model when it is not yet cached.

    Args:
        download_callback (callable, optional): Called without arguments
            when the model has to be downloaded, before doing it.
    """
    if not model_is_valid_cancellable(MODEL_PATH, MODEL_SHA256, should_stop):
        logger.info("Downloading MediaPipe model...")
        if download_callback is not None:
            download_callback()
        download_model(MODEL_URL, MODEL_PATH, MODEL_SHA256,
                       should_stop or (lambda: False),
                       only_if_missing=True)
        logger.info("Model downloaded successfully.")


def _open_embeddings_db(is_running_callback=None):
    """
    Opens (and creates if needed) the local embedding cache database.

    Returns:
        sqlite3.Connection: Connection to the embeddings cache with the
            schema already initialized.
    """
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(
        DB_PATH, timeout=0.1 if is_running_callback is not None else 5.0)
    if is_running_callback is not None:
        conn.set_progress_handler(lambda: int(not is_running_callback()), 1000)

    def initialize():
        # Nothing reads mtime (see embedding_file_states), and it is not
        # written any more. The column stays because the versions up to 2.0.0
        # write it, and they may use the same database.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS embeddings (
                path TEXT PRIMARY KEY,
                mtime REAL,
                embedding BLOB
            )
        """)
        ensure_generation_table(conn)
        conn.commit()

    try:
        _run_embedding_sql(conn, initialize, is_running_callback, rollback=True)
    except BaseException:
        conn.close()
        raise
    return conn


def _embedding_file_stamp(path):
    stat = os.stat(path)
    return (stat.st_dev, stat.st_ino, stat.st_mtime_ns,
            stat.st_ctime_ns, stat.st_size)


def _embedding_stamp_text(stamp):
    return ",".join(str(value) for value in stamp)


def _only_ctime_changed(stored, current):
    """Return whether two stamp texts differ at most in the change time.

    It is what a tag, a rating or the permissions change. The pixels are the
    same, as the duplicate detection also takes them (see _content_stamp in
    duplicatecache).
    """
    stored, current = stored.split(","), current.split(",")
    del stored[3:4], current[3:4]
    return stored == current


class _EmbeddingChangedError(RuntimeError):
    """An image was changed, moved or deleted during the analysis."""


# Times that an analysis is repeated because an image changed meanwhile. Some
# network mounts show every file as changed each time.
_MAX_RETRIES = 10


def _embedding_changed(path):
    return _EmbeddingChangedError(i18nc(
        "@info", "Image changed during similarity analysis; retry: %1", path))


def _repeat_if_changed(analyze):
    """Run an analysis, and again each time that an image changes meanwhile.

    The vectors are kept in the database: only those of the images that
    changed are calculated again.

    Args:
        analyze (Callable[[], object]): The analysis, from the beginning.

    Returns:
        object: What the analysis returns.

    Raises:
        _EmbeddingChangedError: The images did not stop changing.
    """
    for _retry in range(_MAX_RETRIES):
        try:
            return analyze()
        except _EmbeddingChangedError as error:
            logger.info("Analyzing the images again: %s", error)
    return analyze()


def _read_embedding_stamps(paths, stopped, progress=None):
    stamps = {}
    for done, path in enumerate(paths):
        if stopped():
            return None
        if progress is not None and done and done % 200 == 0:
            progress(done)
        try:
            stamps[path] = _embedding_stamp_text(_embedding_file_stamp(path))
        except OSError as error:
            return None, path, error
    return stamps, None, None


def _embedding_stamps(paths, is_running_callback, progress_callback=None):
    """Read the file stamps; ``progress_callback`` gets the files read."""
    paths = tuple(paths)
    if not paths:
        return {} if is_running_callback is None or is_running_callback() else None
    if is_running_callback is None:
        result = _read_embedding_stamps(paths, lambda: False)
    else:
        completed, result = call_abandonable(
            lambda stopped, progress: _read_embedding_stamps(
                paths, stopped, progress if progress_callback else None),
            lambda: not is_running_callback(), progress_callback,
            name="EmbeddingFileStamps",
            wait_for_slot=True)
        if not completed:
            return None
    if result is None:
        return None
    stamps, path, error = result
    if error is not None:
        raise _embedding_changed(path) from error
    return stamps


def _read_rgb_image(path):
    with PIL.Image.open(path) as image:
        return np.array(image.convert("RGB"))


def _file_call(worker, function, args, is_running_callback):
    if worker is None:
        return True, function(*args)
    return worker.call(function, args, lambda: not is_running_callback())


def _existing_files(paths, stopped, extensions=None):
    """Filter paths without retaining any SQLite or Qt objects."""
    found = []
    for path in paths:
        if stopped():
            return None
        if (extensions is None or os.path.splitext(path)[1].lower() in extensions) \
                and os.path.isfile(path):
            found.append(path)
    return found


def _load_current_embeddings(conn, paths, is_running_callback=None,
                             include_vectors=True, progress_callback=None):
    """Load only records whose stored file identity still matches.

    The change time may be another one: the user may tag and rate the images
    during the analysis (see _only_ctime_changed).
    ``progress_callback`` is called with the paths done and their total.
    """
    records = []
    paths = list(dict.fromkeys(paths))
    remaining = set(paths)
    for start in range(0, len(paths), 400):
        if is_running_callback is not None and not is_running_callback():
            return None
        chunk = paths[start:start + 400]
        placeholders = ",".join("?" * len(chunk))
        vector_column = "e.embedding" if include_vectors else "NULL"
        rows = _run_embedding_sql(
            conn, lambda: conn.execute(
                f"SELECT e.path, {vector_column}, s.stamp, "
                "COALESCE(g.generation, 0) FROM embeddings AS e "
                "LEFT JOIN embedding_file_states AS s ON s.path = e.path "
                "LEFT JOIN embedding_generations AS g ON g.path = e.path "
                f"WHERE e.path IN ({placeholders})", chunk).fetchall(),
            is_running_callback)
        stamps = _embedding_stamps((row[0] for row in rows), is_running_callback)
        if stamps is None:
            return None
        for path, embedding, stored_stamp, generation in rows:
            if is_running_callback is not None and not is_running_callback():
                return None
            if stored_stamp != stamps[path] and (
                    stored_stamp is None
                    or not _only_ctime_changed(stored_stamp, stamps[path])):
                raise _embedding_changed(path)
            remaining.discard(path)
            records.append((path, embedding, stored_stamp, generation))
        if progress_callback is not None:
            progress_callback(start + len(chunk), len(paths))
    if remaining:
        raise _embedding_changed(next(iter(remaining)))
    return records


def _check_embedding_snapshot(conn, records, is_running_callback,
                              progress_callback=None):
    current = _load_current_embeddings(
        conn, [row[0] for row in records], is_running_callback,
        include_vectors=False, progress_callback=progress_callback)
    if current is None:
        return False
    expected = {path: (stamp, generation)
                for path, _embedding, stamp, generation in records}
    for path, _embedding, stamp, generation in current:
        if expected[path] != (stamp, generation):
            raise _embedding_changed(path)
    return True


def _store_embedding_batch(conn, entries, is_running_callback=None,
                           file_worker=None):
    """Store a batch only if its files and invalidation generations still match."""
    def store():
        for path, _embedding, _generation, stamp in entries:
            if is_running_callback is not None and not is_running_callback():
                raise _EmbeddingDatabaseCancelled()
            try:
                completed, current_stamp = _file_call(
                    file_worker, _embedding_file_stamp, (path,), is_running_callback)
                if not completed:
                    raise _EmbeddingDatabaseCancelled()
                if current_stamp != stamp:
                    raise _embedding_changed(path)
            except OSError as exc:
                raise _embedding_changed(path) from exc
        try:
            for path, embedding, generation, stamp in entries:
                if is_running_callback is not None and not is_running_callback():
                    raise _EmbeddingDatabaseCancelled()
                result = conn.execute(
                    "INSERT OR REPLACE INTO embeddings (path, embedding) "
                    "SELECT ?, ? WHERE ? = COALESCE("
                    "(SELECT generation FROM embedding_generations WHERE path = ?), 0)",
                    (path, embedding, generation, path))
                if result.rowcount != 1:
                    raise _embedding_changed(path)
                conn.execute(
                    "INSERT OR REPLACE INTO embedding_file_states(path, stamp) VALUES (?, ?)",
                    (path, _embedding_stamp_text(stamp)))
            if is_running_callback is not None and not is_running_callback():
                raise _EmbeddingDatabaseCancelled()
            conn.commit()
        except BaseException:
            conn.rollback()
            raise

    try:
        _run_embedding_sql(conn, store, is_running_callback)
    except _EmbeddingDatabaseCancelled:
        return False
    return True


def _refresh_embeddings(conn, disk_images, progress_callback=None,
                        is_running_callback=None, existing_embeddings=None,
                        check_progress_callback=None, download_callback=None):
    """
    Updates the embedding cache with the current state of the disk images.

    Entries whose files no longer exist on disk are pruned (entries for
    existing files outside ``disk_images`` are preserved). Entries without a
    matching file stamp, including old entries without one, are regenerated
    only when their paths are requested. When only the change time differs
    (tags, rating, permissions), the vector is kept with the new stamp.

    The MediaPipe embedder is created lazily and the whole generation can be
    aborted through ``is_running_callback``.

    Args:
        conn (sqlite3.Connection): Open connection to the embedding cache.
        disk_images (list): Absolute paths of the images expected in cache.
        progress_callback (callable, optional): Called as
            ``(processed, total, message)`` while images are processed.
        is_running_callback (callable, optional): Called with no arguments;
            when it returns False the generation aborts early.
        existing_embeddings (dict, optional): Retained for compatibility; a
            stored file stamp is required even for previously read entries.
        check_progress_callback (callable, optional): Called as
            ``(checked, total)`` while the files are checked, before any
            vector is generated. Needs ``is_running_callback``.
        download_callback (callable, optional): See _download_model_if_needed.

    Returns:
        set | None: Paths regenerated, or None when cancelled.
    """
    _run_embedding_sql(
        conn, lambda: ensure_generation_table(conn), is_running_callback,
        rollback=True)
    cursor = conn.cursor()

    db_mapping = {path: (stamp, has_vector) for path, stamp, has_vector
                  in _run_embedding_sql(
        conn, lambda: cursor.execute(
            "SELECT e.path, s.stamp, e.embedding IS NOT NULL "
            "FROM embeddings AS e "
            "LEFT JOIN embedding_file_states AS s ON s.path = e.path").fetchall(),
        is_running_callback)}
    # The counters of the discarded vectors, whose files may be gone too.
    counted = [path for path, in _run_embedding_sql(
        conn, lambda: cursor.execute(
            "SELECT path FROM embedding_generations").fetchall(),
        is_running_callback)]
    disk_images_set = set(disk_images)

    # Prune only the cache entries whose file no longer exists on disk.
    # Entries outside the current search scope are valid cache data and must
    # be kept, otherwise they would have to be recomputed whenever the set of
    # displayed images changes.
    candidates = [path for path in dict.fromkeys((*db_mapping, *counted))
                  if path not in disk_images_set]
    stale_paths = set()
    check_total = len(candidates) + len(disk_images)

    def check_progress(done, offset):
        if check_progress_callback is not None:
            check_progress_callback(offset + done, check_total)

    if candidates:
        if is_running_callback is None:
            checked = check_paths(candidates)
        else:
            completed, checked = call_abandonable(
                lambda stopped, progress: check_paths(
                    candidates, stopped, progress),
                lambda: not is_running_callback(),
                lambda done, _total: check_progress(done, 0),
                name="EmbeddingCacheCheck",
                wait_for_slot=True)
            if not completed:
                return
        if checked is None or (is_running_callback is not None
                               and not is_running_callback()):
            return
        stale_paths = checked.gone
    if stale_paths:
        def prune():
            for table in ("embeddings", "embedding_file_states",
                          "embedding_generations"):
                cursor.executemany(f"DELETE FROM {table} WHERE path = ?",
                                   [(p,) for p in stale_paths])
            if is_running_callback is not None and not is_running_callback():
                raise _EmbeddingDatabaseCancelled()
            conn.commit()

        _run_embedding_sql(conn, prune, is_running_callback, rollback=True)
        logger.info(f"Removed {len(stale_paths)} stale images from index.")

    # Identify images to add or update.
    stamps = _embedding_stamps(
        disk_images, is_running_callback,
        lambda done: check_progress(done, len(candidates)))
    if stamps is None:
        return
    images_to_process = []
    new_stamps = []
    for path in disk_images:
        if is_running_callback is not None and not is_running_callback():
            return
        stored_stamp, has_vector = db_mapping.get(path, (None, False))
        if stored_stamp == stamps[path]:
            continue
        # An image that could not be read is tried again: its permissions may
        # be what changed.
        if has_vector and stored_stamp is not None \
                and _only_ctime_changed(stored_stamp, stamps[path]):
            new_stamps.append((stamps[path], path, stored_stamp))
        else:
            images_to_process.append(path)

    if new_stamps:
        def update_stamps():
            cursor.executemany(
                "UPDATE embedding_file_states SET stamp = ? "
                "WHERE path = ? AND stamp = ?", new_stamps)
            if is_running_callback is not None and not is_running_callback():
                raise _EmbeddingDatabaseCancelled()
            conn.commit()

        _run_embedding_sql(conn, update_stamps, is_running_callback,
                           rollback=True)

    if not images_to_process:
        return set()

    try:
        _download_model_if_needed(
            download_callback=download_callback,
            should_stop=(lambda: not is_running_callback())
            if is_running_callback is not None else None)
    except ModelOperationCancelled:
        if is_running_callback is not None and not is_running_callback():
            return
        raise
    if is_running_callback is not None and not is_running_callback():
        return

    # Dynamic imports of mediapipe to avoid overhead when not running.
    import mediapipe as mp
    from mediapipe.tasks import python
    from mediapipe.tasks.python import vision

    base_options = python.BaseOptions(model_asset_path=MODEL_PATH)
    options = vision.ImageEmbedderOptions(base_options=base_options,
                                          l2_normalize=True)
    return _generate_embeddings(
        conn, cursor, images_to_process, mp, vision, options,
        progress_callback, is_running_callback)


def _generate_embeddings(conn, cursor, paths, mp, vision, options,
                         progress_callback, is_running_callback):
    file_worker = (AbandonableWorker("EmbeddingImageIO")
                   if is_running_callback is not None else None)
    try:
        if is_running_callback is not None and not is_running_callback():
            return
        return _generate_embedding_batch(
            conn, cursor, paths, mp, vision, options, progress_callback,
            is_running_callback, file_worker)
    finally:
        if file_worker is not None:
            file_worker.close()


def _generate_embedding_batch(conn, cursor, images_to_process, mp, vision, options,
                              progress_callback, is_running_callback, file_worker):
    total = len(images_to_process)
    processed = 0
    pending = []

    with vision.ImageEmbedder.create_from_options(options) as embedder:
        for path in images_to_process:
            if is_running_callback is not None \
                    and not is_running_callback():
                logger.info("Vector generation aborted by user.")
                return

            rows = _run_embedding_sql(
                conn, lambda: cursor.execute(
                    "SELECT generation FROM embedding_generations WHERE path = ?",
                    (path,)).fetchall(), is_running_callback)
            generation = rows[0][0] if rows else 0
            try:
                completed, current_stat = _file_call(
                    file_worker, os.stat, (path,), is_running_callback)
                if not completed:
                    return
            except OSError as exc:
                raise _embedding_changed(path) from exc
            stamp = (current_stat.st_dev, current_stat.st_ino,
                     current_stat.st_mtime_ns, current_stat.st_ctime_ns,
                     current_stat.st_size)

            # A NULL embedding records that this version of the file cannot
            # be embedded, so it is not retried on every search until its
            # file identity changes. Readers skip NULL embeddings.
            # Only problems with the file itself (unreadable or corrupt
            # image, no embedding produced) are recorded; embedder errors
            # are retried on the next search.
            emb_bytes = None
            try:
                completed, image_np = _file_call(
                    file_worker, _read_rgb_image, (path,), is_running_callback)
                if not completed:
                    return
            except Exception as e:
                logger.warning(f"Failed to read image {path}: {e}")
            else:
                try:
                    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB,
                                        data=image_np)
                    emb_res = embedder.embed(mp_image)
                    if emb_res.embeddings:
                        emb_arr = np.array(emb_res.embeddings[0].embedding,
                                           dtype=np.float32)
                        emb_bytes = emb_arr.tobytes()
                    else:
                        logger.warning(f"No embedding produced for image {path}")
                except Exception as e:
                    logger.warning(f"Failed to embed image {path}: {e}")
                    raise RuntimeError(i18nc(
                        "@info", "Could not calculate image embedding: %1 (%2)",
                        path, str(e))) from e
            pending.append((path, emb_bytes, generation, stamp))

            processed += 1
            if is_running_callback is not None and not is_running_callback():
                logger.info("Vector generation aborted by user.")
                return
            if len(pending) >= 50:
                if not _store_embedding_batch(
                        conn, pending, is_running_callback, file_worker):
                    return
                pending.clear()
            if progress_callback is not None:
                progress_callback(processed, total,
                                  i18nc("@info:status",
                                        "Generating AI vectors %1/%2",
                                        processed, total))
    if pending:
        if not _store_embedding_batch(conn, pending, is_running_callback, file_worker):
            return
    return set(images_to_process)


def _embed_single_image(path, query_image=None, is_running_callback=None,
                        download_callback=None):
    """
    Computes the MediaPipe embedding of a single image.

    Args:
        path (str): Absolute path of the image.
        query_image (QImage, optional): In-memory image to embed instead.
        is_running_callback (callable, optional): Polled during model download.
        download_callback (callable, optional): See _download_model_if_needed.

    Returns:
        numpy.ndarray | None: The embedding vector, or None when the model
            is unavailable or the image cannot be processed.
    """
    _download_model_if_needed(
        download_callback=download_callback,
        should_stop=(lambda: not is_running_callback())
        if is_running_callback is not None else None)
    if is_running_callback is not None and not is_running_callback():
        return None
    try:
        import mediapipe as mp
        from mediapipe.tasks import python
        from mediapipe.tasks.python import vision
        base_options = python.BaseOptions(model_asset_path=MODEL_PATH)
        options = vision.ImageEmbedderOptions(base_options=base_options,
                                              l2_normalize=True)
        with vision.ImageEmbedder.create_from_options(options) as embedder:
            if query_image is None:
                if is_running_callback is None:
                    image_np = _read_rgb_image(path)
                else:
                    completed, image_np = call_abandonable(
                        lambda _stopped, _progress: _read_rgb_image(path),
                        lambda: not is_running_callback(),
                        name="EmbeddingQueryImage", wait_for_slot=True)
                    if not completed:
                        return None
            else:
                rgb_img = query_image.convertToFormat(QImage.Format_RGB888)
                rows = np.frombuffer(rgb_img.constBits(), dtype=np.uint8).reshape(
                    rgb_img.height(), rgb_img.bytesPerLine())
                image_np = rows[:, :rgb_img.width() * 3].reshape(
                    rgb_img.height(), rgb_img.width(), 3).copy()
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB,
                                data=image_np)
            emb_res = embedder.embed(mp_image)
            if emb_res.embeddings:
                return np.array(emb_res.embeddings[0].embedding,
                                dtype=np.float32)
    except Exception as e:
        logger.error(f"Failed to embed image {path}: {e}")
    return None


def _build_faiss_index(embeddings_np):
    """
    Builds a normalized inner-product index, using the NVIDIA GPU when
    available and falling back to the CPU otherwise.

    Args:
        embeddings_np (numpy.ndarray): Row-major matrix of embeddings; it is
            L2-normalized in place.

    Returns:
        faiss.IndexFlatIP: The ready-to-query index.
    """
    normalized = np.ascontiguousarray(embeddings_np, dtype=np.float32)
    faiss.normalize_L2(normalized)
    index_cpu = faiss.IndexFlatIP(_EMBEDDING_DIM)
    try:
        res = faiss.StandardGpuResources()
        index = faiss.index_cpu_to_gpu(res, 0, index_cpu)
        logger.info("FAISS is using the GPU (NVIDIA).")
    except Exception as gpu_err:
        logger.warning("Could not initialize FAISS on GPU, "
                       f"falling back to CPU. Error: {gpu_err}")
        index = index_cpu
    index.add(normalized)
    return index


# The index of the last similar-image search scope is kept for the next
# search: building it means reading every vector of the scope from SQLite,
# stacking and normalizing them, which takes seconds for tens of thousands of
# images, while checking that nothing changed only reads the stamps. It is
# replaced when the scope, a file stamp or an invalidation generation changes,
# and is not kept past this size (the index holds a copy of the vectors).
_SIMILAR_INDEX_MAX_BYTES = 256 * 1024 * 1024
_similar_index_lock = threading.Lock()
_similar_index = None


class _SimilarIndex:
    """A FAISS index with the paths and record versions it was built from."""

    def __init__(self, signature, paths, index):
        self.signature = signature
        self.paths = paths
        self.rows = {path: row for row, path in enumerate(paths)}
        self.index = index
        # FAISS GPU indexes must not be searched from two threads at once.
        self.lock = threading.Lock()

    def search(self, query, k):
        with self.lock:
            return self.index.search(query, k)

    def vector(self, path):
        """Return the stored vector of ``path``, or None."""
        row = self.rows.get(path)
        if row is None:
            return None
        try:
            with self.lock:
                return np.asarray(self.index.reconstruct(row), dtype=np.float32)
        except Exception:  # noqa: BLE001 - not every index type reconstructs
            logger.debug("Could not reconstruct the vector of %s", path)
            return None


def _cached_similar_index(signature):
    with _similar_index_lock:
        entry = _similar_index
    if entry is not None and entry.signature == signature:
        return entry
    return None


def _remember_similar_index(entry):
    global _similar_index
    size = len(entry.paths) * _EMBEDDING_DIM * 4
    with _similar_index_lock:
        _similar_index = entry if size <= _SIMILAR_INDEX_MAX_BYTES else None


def release_similar_index():
    """Free the index kept from the last similar-image search."""
    global _similar_index
    with _similar_index_lock:
        _similar_index = None


def _load_embedding_vectors(conn, signature, is_running_callback=None,
                            progress_callback=None):
    """Load the vectors of ``signature``'s paths, as validated before.

    ``signature`` maps each path to the ``(stamp, generation)`` checked
    against its file; a vector whose record changed since is an error, as in
    _load_current_embeddings, so the files are not checked again.
    ``progress_callback`` is called with the paths done and their total.

    Returns:
        list | None: ``(path, embedding bytes)`` pairs, or None if stopped.
    """
    paths = list(signature)
    records = []
    for start in range(0, len(paths), 400):
        if is_running_callback is not None and not is_running_callback():
            return None
        chunk = paths[start:start + 400]
        placeholders = ",".join("?" * len(chunk))
        rows = _run_embedding_sql(
            conn, lambda: conn.execute(
                "SELECT e.path, e.embedding, s.stamp, "
                "COALESCE(g.generation, 0) FROM embeddings AS e "
                "LEFT JOIN embedding_file_states AS s ON s.path = e.path "
                "LEFT JOIN embedding_generations AS g ON g.path = e.path "
                f"WHERE e.path IN ({placeholders})", chunk).fetchall(),
            is_running_callback)
        if len(rows) != len(chunk):
            found = {row[0] for row in rows}
            raise _embedding_changed(next(p for p in chunk if p not in found))
        for path, embedding, stamp, generation in rows:
            if signature[path] != (stamp, generation):
                raise _embedding_changed(path)
            records.append((path, embedding))
        if progress_callback is not None:
            progress_callback(start + len(chunk), len(paths))
    return records


def _build_similar_index(signature, records):
    """Build the search index of ``records`` (see _load_embedding_vectors)."""
    paths_list = []
    vectors = []
    for path, emb_bytes in records:
        if emb_bytes:
            emb = np.frombuffer(emb_bytes, dtype=np.float32)
            if emb.shape[0] == _EMBEDDING_DIM:
                paths_list.append(path)
                vectors.append(emb)
    index = None
    if vectors:
        embeddings_np = np.vstack(vectors).astype(np.float32)
        del vectors
        if len(paths_list) > _GPU_MAX_K:
            # Every match is wanted, and the GPU returns at most
            # _GPU_MAX_K of them: build the CPU index directly.
            faiss.normalize_L2(embeddings_np)
            index = faiss.IndexFlatIP(_EMBEDDING_DIM)
            index.add(embeddings_np)
        else:
            index = _build_faiss_index(embeddings_np)
    return _SimilarIndex(signature, paths_list, index)


class FaissPairSearcher:
    """
    Finds all visually similar image pairs in a set of paths.

    This class is not a QThread: it runs in the calling thread and is used
    by the duplicate detection pipeline to complement the perceptual hash
    search. It reuses the persistent MediaPipe embedding cache
    (``faiss_embeddings.db``) and reports pairs whose cosine similarity is at
    or above the configured threshold.

    The similarity percentage reported by this class (embedding cosine
    similarity) is NOT directly comparable to the perceptual hash percentage
    produced by the duplicate detector: the two values measure different
    visual properties on different scales.

    Attributes:
        paths (list): Absolute normalized paths of the images to compare.
        threshold (int): Minimum similarity percentage (0-100).
        top_k (int): Number of nearest neighbours considered per image;
            bounds the number of reported pairs.
    """

    def __init__(self, paths, threshold, top_k=DUPLICATE_AI_TOPK_DEFAULT,
                 progress_callback=None, is_running_callback=None,
                 search_progress_callback=None, neighbor_snapshot=None,
                 download_callback=None):
        """
        Initializes the pair searcher.

        Args:
            paths (list): Absolute paths of the images to compare.
            threshold (int): Minimum similarity percentage (0-100).
            top_k (int, optional): Nearest neighbours considered per image.
            progress_callback (callable, optional): Called as
                ``(processed, total, message)`` while images are processed.
            is_running_callback (callable, optional): Polled to allow the
                caller to abort the search; must return True to keep going.
            search_progress_callback (callable, optional): Called with
                ``(processed, total)`` during the all-pairs search.
            neighbor_snapshot (dict, optional): ``neighbor_snapshot`` of an
                earlier search, of these or other paths. Only the images added,
                removed or with another vector since then are searched.
            download_callback (callable, optional): See _download_model_if_needed.
        """
        # Repeated paths would produce duplicated FAISS rows and an invalid
        # neighbor snapshot that forces a full rebuild on every run.
        self.paths = list(dict.fromkeys(
            os.path.abspath(os.path.normpath(p)) for p in paths))
        self.threshold = threshold
        self.top_k = max(1, int(top_k))
        self._progress_callback = progress_callback
        self._is_running_callback = is_running_callback
        self._search_progress_callback = search_progress_callback
        self._download_callback = download_callback
        self._previous_neighbors = neighbor_snapshot
        self.neighbor_snapshot = None

    def _is_running(self):
        """Returns True when the caller did not request an abort."""
        if self._is_running_callback is None:
            return True
        try:
            return bool(self._is_running_callback())
        except Exception:
            return False

    def run(self):
        """
        Computes the missing embeddings and searches all image pairs.

        Returns:
            list: Tuples ``(path1, path2, similarity_pct)`` with
                ``path1 < path2`` and similarity at or above the threshold,
                ordered by descending similarity.
        """
        self.neighbor_snapshot = None
        try:
            return _repeat_if_changed(self._run)
        except _EmbeddingDatabaseCancelled:
            return []

    def _run(self):
        if not self.paths or not self._is_running():
            return []

        input_paths = tuple(self.paths)
        completed, paths = call_abandonable(
            lambda stopped, _progress: _existing_files(input_paths, stopped),
            lambda: not self._is_running(), name="FaissPairPaths",
            wait_for_slot=True)
        if not completed or paths is None or not self._is_running():
            return []
        self.paths = paths
        if not paths:
            return []

        pairs = {}

        conn = _open_embeddings_db(self._is_running)
        try:
            _refresh_embeddings(
                conn, self.paths,
                progress_callback=self._progress_callback,
                is_running_callback=self._is_running,
                download_callback=self._download_callback)
            if not self._is_running():
                return []

            # Load exactly the embeddings of the requested paths. The query
            # is chunked to stay below SQLite's variable-number limit.
            paths_list = []
            embeddings_list = []
            vectors = {}
            records = _load_current_embeddings(conn, self.paths, self._is_running)
            if records is None:
                return []
            for path, emb_bytes, _stamp, _generation in records:
                if emb_bytes:
                    emb = np.frombuffer(emb_bytes, dtype=np.float32)
                    if emb.shape[0] == _EMBEDDING_DIM:
                        paths_list.append(path)
                        embeddings_list.append(emb)
                        vectors[path] = hashlib.blake2b(
                            emb_bytes, digest_size=8).digest()
        finally:
            conn.close()

        if not paths_list or not self._is_running():
            return []

        # Build the index and perform batched searches.
        embeddings_np = np.vstack(embeddings_list).astype(np.float32)
        index = _build_faiss_index(embeddings_np)

        n = len(paths_list)
        k = min(self.top_k + 1, n)
        if hasattr(faiss, 'GpuIndex') and isinstance(index, faiss.GpuIndex) and k > _GPU_MAX_K:
            logger.info(f"Requested k={k} exceeds GPU constraints; "
                        f"capping k at {_GPU_MAX_K} for CUDA execution.")
            k = _GPU_MAX_K

        previous = self._previous_neighbors
        valid_previous = (
            isinstance(previous, dict)
            and previous.get("top_k") == self.top_k
            and isinstance(previous.get("neighbors"), dict)
            and isinstance(previous.get("vectors"), dict)
            and previous["vectors"].keys() == previous["neighbors"].keys()
            and all(
                isinstance(path, str) and isinstance(value, list)
                and all(isinstance(item, list) and len(item) == 2
                        and isinstance(item[0], str)
                        and isinstance(item[1], (int, float))
                        and math.isfinite(item[1]) for item in value)
                for path, value in previous["neighbors"].items()))
        if valid_previous:
            previous_rows = previous["neighbors"]
            previous_k = min(self.top_k + 1, len(previous_rows))
            if hasattr(faiss, 'GpuIndex') and isinstance(index, faiss.GpuIndex):
                previous_k = min(previous_k, _GPU_MAX_K)
            valid_previous = all(
                len(value) == previous_k
                and len({item[0] for item in value}) == len(value)
                and all(item[0] in previous_rows for item in value)
                for value in previous_rows.values())
        if previous is not None and not valid_previous:
            logger.info("The cached AI neighbors cannot be used; rebuilding them.")
        old_neighbors = previous["neighbors"] if valid_previous else {}
        # The neighbors of an image depend only on the vectors.
        old_paths = {path for path in old_neighbors
                     if path in vectors and vectors[path] == previous["vectors"][path]}
        removed = set(old_neighbors) - old_paths
        new_rows = [i for i, path in enumerate(paths_list) if path not in old_paths]
        affected_rows = [
            i for i, path in enumerate(paths_list) if path in old_paths
            and any(neighbor[0] in removed for neighbor in old_neighbors[path])]
        full_rows = list(range(n)) if not valid_previous else new_rows + affected_rows
        affected_set = set(affected_rows)
        unaffected_rows = ([] if not valid_previous else [
            i for i, path in enumerate(paths_list)
            if path in old_paths and i not in affected_set])
        neighbors = {}
        total_queries = len(full_rows) + (len(unaffected_rows) if new_rows else 0)
        processed = 0
        if self._search_progress_callback is not None:
            self._search_progress_callback(0, total_queries)

        def search(search_index, query_rows, target_rows, search_k, batch=128):
            nonlocal processed
            for start in range(0, len(query_rows), batch):
                if not self._is_running():
                    break
                rows = query_rows[start:start + batch]
                distances, indexes = search_index.search(embeddings_np[rows], search_k)
                for i, dists, neigh in zip(rows, distances, indexes):
                    yield i, [(target_rows[j], float(dist))
                              for dist, j in zip(dists, neigh) if j >= 0]
                processed += len(rows)
                if self._search_progress_callback is not None:
                    self._search_progress_callback(processed, total_queries)

        for i, found in search(index, full_rows, list(range(n)), k):
            neighbors[paths_list[i]] = [[paths_list[j], score] for j, score in found]

        path_indexes = {path: i for i, path in enumerate(paths_list)}
        if new_rows and unaffected_rows and self._is_running():
            new_index = _build_faiss_index(embeddings_np[new_rows].copy())
            new_k = min(k, len(new_rows))
            if hasattr(faiss, 'GpuIndex') and isinstance(new_index, faiss.GpuIndex):
                new_k = min(new_k, _GPU_MAX_K)
            tie_rows = []
            for i, found in search(
                    new_index, unaffected_rows, new_rows, new_k, batch=1024):
                previous_row = old_neighbors[paths_list[i]]
                # Most images are not near any of the new ones.
                if (len(previous_row) == k and found
                        and found[0][1] < previous_row[-1][1] - 1e-6):
                    neighbors[paths_list[i]] = previous_row
                    continue
                old = [(path_indexes[p], score) for p, score in previous_row
                       if p in path_indexes]
                combined = sorted(old + found, key=lambda item: (item[1], item[0]),
                                  reverse=True)
                if len(combined) > k and abs(combined[k - 1][1] - combined[k][1]) < 1e-6:
                    tie_rows.append(i)
                else:
                    neighbors[paths_list[i]] = [
                        [paths_list[j], score] for j, score in combined[:k]]
            total_queries += len(tie_rows)
            for i, found in search(index, tie_rows, list(range(n)), k):
                neighbors[paths_list[i]] = [[paths_list[j], score] for j, score in found]
        else:
            for i in unaffected_rows:
                neighbors[paths_list[i]] = old_neighbors[paths_list[i]]

        if not self._is_running():
            return []

        for path, found in neighbors.items():
            i = path_indexes[path]
            for target_path, dist in found:
                target = path_indexes[target_path]
                if target == i:
                    continue
                sim_pct = int(max(0.0, min(1.0, dist)) * 100)
                if sim_pct < self.threshold:
                    continue
                key = (min(i, target), max(i, target))
                if key not in pairs or pairs[key][2] < sim_pct:
                    pairs[key] = (paths_list[key[0]], paths_list[key[1]], sim_pct)

        results = sorted(pairs.values(),
                         key=lambda item: item[2], reverse=True)
        conn = _open_embeddings_db(self._is_running)
        try:
            if not _check_embedding_snapshot(conn, records, self._is_running):
                return []
        finally:
            conn.close()
        self.neighbor_snapshot = {"top_k": self.top_k, "neighbors": neighbors,
                                  "vectors": vectors}
        return results


class FAISSSimilarSearchWorker(QThread):
    """
    Worker thread that finds images similar to a target image.

    The worker scans the whitelisted/blacklisted folders - or, when a set of
    ``visible_paths`` is provided, only those - updates the local embedding
    cache (``faiss_embeddings.db``) using the MediaPipe MobileNet V3 Small
    image embedder, and searches an in-memory FAISS index to rank images by
    cosine similarity against the target embedding.

    Signals:
        progress_update: Emitted with ``(current, total, message)`` progress.
        results_found: Emitted with the list of ``(path, similarity)`` results.
        finished: Emitted when the whole search has completed.
    """
    progress_update = Signal(int, int, str)
    results_found = Signal(list)  # List of (path, similarity)
    error = Signal(str)
    finished = Signal()

    def __init__(self, target_path, threshold, whitelist_str, blacklist_str,
                 visible_paths=None, query_image=None):
        """
        Initializes the FAISSSimilarSearchWorker.

        Args:
            target_path (str): Path of the image to find similar images for.
            threshold (int): Minimum similarity percentage (0-100) required
                for a result to be reported.
            whitelist_str (str | Iterable[str]): Allowed paths, as a list
                or comma separated; defaults to the target's directory
                when empty.
            blacklist_str (str | Iterable[str]): Excluded paths, the same.
            visible_paths (list, optional): When provided, only these paths are
                searched instead of walking the whitelist/blacklist folders.
                The original display order of the thumbnails is preserved.
            query_image (QImage, optional): Selection to embed without caching.
        """
        super().__init__()
        self.target_path = os.path.abspath(os.path.normpath(target_path))
        self.query_image = query_image
        self.threshold = threshold
        self._is_running = True
        self._last_progress = 0.0
        self.scan_hidden_dirs = APP_CONFIG.get(
            "scan_hidden_dirs", SCANNER_SETTINGS_DEFAULTS["scan_hidden_dirs"])
        self.scan_hidden_files = APP_CONFIG.get(
            "scan_hidden_files", SCANNER_SETTINGS_DEFAULTS["scan_hidden_files"])

        self.whitelist = list(parse_folder_list(whitelist_str))
        self.blacklist = list(parse_folder_list(blacklist_str))

        # Fallback if whitelist is empty
        if not self.whitelist:
            self.whitelist = [os.path.dirname(self.target_path)]

        # When the search scope is restricted to the displayed thumbnails,
        # keep the display order and drop duplicates while building a set for
        # fast containment checks during the search pipeline.
        self.visible_paths = []
        self.visible_paths_set = set()
        if visible_paths:
            seen = set()
            for path in visible_paths:
                abs_path = os.path.abspath(os.path.normpath(path))
                if abs_path not in seen:
                    seen.add(abs_path)
                    self.visible_paths.append(abs_path)
            self.visible_paths_set = seen

    def request_stop(self):
        """Ask the worker to abort, without waiting for it."""
        self._is_running = False

    def stop(self):
        """Ask the worker to abort and wait for it, for a bounded time."""
        stop_thread(self)

    def _get_all_images(self):
        """
        Collects all image files allowed under the whitelisted paths.

        When the search scope was restricted through ``visible_paths``, the
        folder walk is skipped and only those paths are collected (keeping
        the original display order); files that no longer exist on disk or do
        not have a supported image extension are skipped.

        Otherwise the whitelist and blacklist folders are walked with the
        rule shared by every library feature (see imagelibrary): the closest
        entry decides, and whitelisted image files are included too.

        Returns:
            list: Unique absolute paths of the allowed images.
        """
        if self.visible_paths:
            paths = tuple(self.visible_paths)
            completed, found = call_abandonable(
                lambda stopped, _progress: _existing_files(
                    paths, stopped, IMAGE_EXTENSIONS),
                lambda: not self._is_running, name="SimilarVisiblePaths")
            return found if completed and found is not None else []

        # The background walk lets stop() return at once, even while a
        # folder of a slow mount is being listed.
        images = []
        for path in iter_library_images_background(
                (self.whitelist, self.blacklist, self.scan_hidden_dirs,
                 self.scan_hidden_files),
                lambda: not self._is_running):
            images.append(path)
            if self._progress_due():
                self.progress_update.emit(0, 0, i18nc(
                    "@info:status", "Listing images: %1 found", len(images)))
        return images

    def _progress_due(self):
        """Whether enough time has passed to report the progress again."""
        now = time.monotonic()
        if now - self._last_progress < _PROGRESS_INTERVAL:
            return False
        self._last_progress = now
        return True

    def _report_checked(self, done, total):
        if done >= total or self._progress_due():
            self.progress_update.emit(done, total, i18nc(
                "@info:status", "Checking images %1/%2", done, total))

    def _report_cache_read(self, done, total):
        if done >= total or self._progress_due():
            self.progress_update.emit(done, total, i18nc(
                "@info:status", "Reading the AI cache %1/%2", done, total))

    def _report_vectors_loaded(self, done, total):
        if done >= total or self._progress_due():
            self.progress_update.emit(done, total, i18nc(
                "@info:status", "Loading AI vectors %1/%2", done, total))

    def _report_download(self):
        self.progress_update.emit(0, 0, i18nc(
            "@info:status", "Downloading the AI model..."))

    def _report_searching(self):
        self.progress_update.emit(0, 0, i18nc(
            "@info:status", "Searching similar images..."))

    def _report_verified(self, done, total):
        if done >= total or self._progress_due():
            self.progress_update.emit(done, total, i18nc(
                "@info:status", "Verifying the results %1/%2", done, total))

    def _init_db(self):
        """
        Opens (and creates if needed) the local embedding cache database.

        Returns:
            sqlite3.Connection: Connection to the embeddings cache.
        """
        return _open_embeddings_db()

    def run(self):
        """
        Executes the similar-image search pipeline in the worker thread.

        It is repeated if an image changes in the middle of it.
        """
        conn = None
        try:
            conn = _open_embeddings_db(lambda: self._is_running)
            results = _repeat_if_changed(lambda: self._search(conn))
            if results is not None:
                self.results_found.emit(results)

        except Exception as e:
            if self._is_running:
                logger.error(f"FAISSSimilarSearchWorker error: {e}", exc_info=True)
                self.error.emit(str(e))
        finally:
            if conn:
                conn.close()
            self.finished.emit()

    def _search(self, conn):
        """
        Searches the images that are similar to the target.

        It scans the filesystem for allowed images, evicts stale cache
        entries, embeds the new or modified images with the MediaPipe model
        and builds a FAISS inner-product index (GPU accelerated when an
        NVIDIA device is available).

        Args:
            conn (sqlite3.Connection): Open connection to the embedding cache.

        Returns:
            list | None: The ``(path, similarity)`` results at or above the
                configured threshold, or None when stopped.
        """
        # 1. Scan filesystem for allowed images. The database cannot hold
        # the names that are not UTF-8.
        self.progress_update.emit(0, 0, i18nc(
            "@info:status", "Listing the library images..."))
        disk_images = [path for path in self._get_all_images()
                       if is_encodable(path)]
        if not self._is_running:
            return
        disk_images_set = set(disk_images)

        # Ensure target image is in the set to be indexed
        if self.target_path not in disk_images_set:
            target_path = self.target_path
            completed, exists = call_abandonable(
                lambda _stopped, _progress: os.path.exists(target_path),
                lambda: not self._is_running, name="SimilarTargetPath")
            if not completed or not self._is_running:
                return
            if exists and is_encodable(target_path):
                disk_images.append(target_path)
                disk_images_set.add(target_path)

        # 2-5. Refresh the embedding cache (prunes deleted files and
        # generates vectors for new/modified images).
        _refresh_embeddings(
            conn, disk_images,
            progress_callback=lambda cur, total, msg:
            self.progress_update.emit(cur, total, msg),
            is_running_callback=lambda: self._is_running,
            check_progress_callback=self._report_checked,
            download_callback=self._report_download)
        if not self._is_running:
            return

        # 6. Load the embeddings from DB to build FAISS index. When the
        # search is restricted to the displayed thumbnails, only the
        # entries belonging to that scope are taken into the index.
        selected_paths = (disk_images_set & self.visible_paths_set
                          if self.visible_paths_set else disk_images_set)
        validated_paths = set(selected_paths)
        if self.query_image is None and self.target_path in disk_images_set:
            validated_paths.add(self.target_path)
        # Only the stamps are read here; the vectors are read when the
        # index of this scope has to be built again.
        all_db_records = _load_current_embeddings(
            conn, validated_paths, lambda: self._is_running,
            include_vectors=False,
            progress_callback=self._report_cache_read)
        if all_db_records is None:
            return
        versions = {path: (stamp, generation)
                    for path, _embedding, stamp, generation in all_db_records}
        signature = {path: version for path, version in versions.items()
                     if path in selected_paths}
        entry = _cached_similar_index(signature)
        if entry is None:
            records = _load_embedding_vectors(
                conn, signature, lambda: self._is_running,
                self._report_vectors_loaded)
            if records is None:
                return
            self._report_searching()
            entry = _build_similar_index(signature, records)
            del records
            _remember_similar_index(entry)
        if not self._is_running:
            return

        self._report_searching()
        target_emb = None
        if self.query_image is not None:
            target_emb = _embed_single_image(
                self.target_path, self.query_image,
                is_running_callback=lambda: self._is_running,
                download_callback=self._report_download)
            if target_emb is None:
                raise ValueError("Could not calculate selection embedding")
        else:
            target_emb = entry.vector(self.target_path)
            if target_emb is None and self.target_path in versions:
                target_records = _load_embedding_vectors(
                    conn, {self.target_path: versions[self.target_path]},
                    lambda: self._is_running)
                if target_records is None:
                    return
                emb_bytes = target_records[0][1]
                if emb_bytes:
                    emb = np.frombuffer(emb_bytes, dtype=np.float32)
                    if emb.shape[0] == _EMBEDDING_DIM:
                        target_emb = emb
            if target_emb is None and (
                    self.target_path in disk_images_set
                    or not is_encodable(self.target_path)):
                # Calculate query target embedding if not already cached.
                # The connection is not safe to share across threads, so
                # the helper reopens the cache on its own; the query
                # vector is still inserted by _refresh_embeddings above
                # for new images.
                target_emb = _embed_single_image(
                    self.target_path,
                    is_running_callback=lambda: self._is_running,
                    download_callback=self._report_download)

        paths_list = entry.paths
        results = []
        if target_emb is not None and entry.index is not None:
            query_emb = target_emb.reshape(1, 1024).astype(np.float32)
            faiss.normalize_L2(query_emb)

            # Search all of them
            k = len(paths_list)
            distances, indexes = entry.search(query_emb, k)

            for dist, idx in zip(distances[0], indexes[0]):
                if idx < 0 or idx >= len(paths_list):
                    continue
                matched_path = paths_list[idx]
                if self.query_image is None and matched_path == self.target_path:
                    continue

                # Convert cosine similarity (-1 to 1) to percentage (0 to 100)
                sim_pct = int(max(0.0, min(1.0, dist)) * 100)
                if sim_pct >= self.threshold:
                    results.append((matched_path, sim_pct))

        results.sort(key=lambda x: x[1], reverse=True)
        if not _check_embedding_snapshot(
                conn, all_db_records, lambda: self._is_running,
                self._report_verified):
            return
        return results
