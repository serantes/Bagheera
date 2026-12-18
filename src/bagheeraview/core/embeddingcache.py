"""Shared SQLite schema and cleanup of the embedding cache."""
import os
import sqlite3
import time
from contextlib import closing

from .constants import FAISS_EMBEDDINGS_DB_PATH

# How long forget_embeddings waits for another writer.
_LOCK_WAIT_SECONDS = 5.0
# Every table, all of them keyed by path.
_TABLES = ("embeddings", "embedding_file_states", "embedding_generations")


def ensure_generation_table(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS embedding_generations (
            path TEXT PRIMARY KEY,
            generation INTEGER NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS embedding_file_states (
            path TEXT PRIMARY KEY,
            stamp TEXT NOT NULL
        )
    """)


def _is_encodable(path):
    """Return whether SQLite can hold a path (names that are not UTF-8 cannot)."""
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _existing_tables(conn):
    """Return the tables of the cache that exist (they are created on demand)."""
    names = {name for name, in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")}
    return [table for table in _TABLES if table in names]


def stored_embedding_paths():
    """Return the files with any data in the cache.

    Returns:
        dict[str, set[int]]: Path to the device the file was in, or to an
        empty set when unknown.

    Raises:
        sqlite3.Error: The database cannot be read.
    """
    paths = {}
    if not os.path.exists(FAISS_EMBEDDINGS_DB_PATH):
        return paths
    with closing(sqlite3.connect(FAISS_EMBEDDINGS_DB_PATH,
                                 timeout=_LOCK_WAIT_SECONDS)) as conn:
        for table in _existing_tables(conn):
            column = "stamp" if table == "embedding_file_states" else "''"
            for path, stamp in conn.execute(
                    f"SELECT path, {column} FROM {table}"):
                devices = paths.setdefault(path, set())
                # The stamp starts with st_dev (see faiss_worker).
                device = stamp.split(",", 1)[0]
                if device.isdecimal():
                    devices.add(int(device))
    return paths


def forget_embeddings(paths, should_stop=None):
    """Delete the vectors of deleted files.

    A vector being calculated meanwhile is not stored: its file is checked
    again before (see faiss_worker._store_embedding_batch).

    Args:
        paths (Iterable[str]): The deleted paths.
        should_stop (Callable[[], bool] | None): Polled while the database is
            locked by another thread.

    Returns:
        bool: False when stopped first.

    Raises:
        sqlite3.Error: The database cannot be changed.
    """
    parameters = [(path,) for path in paths if _is_encodable(path)]
    if not parameters or not os.path.exists(FAISS_EMBEDDINGS_DB_PATH):
        return True
    deadline = time.monotonic() + _LOCK_WAIT_SECONDS
    with closing(sqlite3.connect(FAISS_EMBEDDINGS_DB_PATH, timeout=0.1)) as conn:
        while should_stop is None or not should_stop():
            try:
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    for table in _existing_tables(conn):
                        conn.executemany(
                            f"DELETE FROM {table} WHERE path = ?", parameters)
                return True
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode & 0xff not in (
                        sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) or \
                        time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
    return False


def stored_pair_similarities(pairs):
    """Return the AI similarity of some pairs from their stored vectors.

    The vectors are not checked against their files: a pair whose files
    changed is not relied on anyway (see DuplicateCache._refresh_exceptions).

    Args:
        pairs (Iterable[tuple[str, str]]): The paths of each pair.

    Returns:
        dict[tuple[str, str], int | None]: The cosine similarity percentage
        of each pair, as the duplicate detection rounds it, or None when a
        vector is missing.

    Raises:
        sqlite3.Error: The database cannot be read.
    """
    import numpy as np

    pairs = list(pairs)
    paths = sorted({path for pair in pairs for path in pair
                    if _is_encodable(path)})
    vectors = {}
    if paths and os.path.exists(FAISS_EMBEDDINGS_DB_PATH):
        with closing(sqlite3.connect(FAISS_EMBEDDINGS_DB_PATH,
                                     timeout=_LOCK_WAIT_SECONDS)) as conn:
            if "embeddings" in _existing_tables(conn):
                for start in range(0, len(paths), 400):
                    chunk = paths[start:start + 400]
                    placeholders = ",".join("?" * len(chunk))
                    for path, blob in conn.execute(
                            "SELECT path, embedding FROM embeddings "
                            f"WHERE path IN ({placeholders})", chunk):
                        if not blob:
                            continue
                        vector = np.frombuffer(blob, dtype=np.float32)
                        norm = float(np.linalg.norm(vector))
                        if norm > 0:
                            vectors[path] = vector / norm
    result = {}
    for first, second in pairs:
        vector1, vector2 = vectors.get(first), vectors.get(second)
        if vector1 is None or vector2 is None or \
                vector1.shape != vector2.shape:
            result[(first, second)] = None
            continue
        cosine = float(np.dot(vector1, vector2))
        result[(first, second)] = int(max(0.0, min(1.0, cosine)) * 100)
    return result
