"""Shared SQLite schema and cleanup of the embedding cache."""
import os
import sqlite3
import time
from contextlib import closing

from .constants import FAISS_EMBEDDINGS_DB_PATH

# How long forget_embeddings waits for another writer.
_LOCK_WAIT_SECONDS = 5.0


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
                    tables = {name for name, in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'")}
                    for table in ("embeddings", "embedding_file_states",
                                  "embedding_generations"):
                        if table in tables:
                            conn.executemany(
                                f"DELETE FROM {table} WHERE path = ?",
                                parameters)
                return True
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode & 0xff not in (
                        sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) or \
                        time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
    return False
