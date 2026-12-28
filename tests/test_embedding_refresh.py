"""Tests of what makes the similarity vectors be calculated again."""
import os
import sqlite3
import sys
from types import SimpleNamespace

import pytest

from bagheeraview.core import faiss_worker


@pytest.fixture
def vectors(tmp_path, monkeypatch):
    """Yield an open database, two images with vectors and what is read."""
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    monkeypatch.setattr(faiss_worker, "_download_model_if_needed",
                        lambda **_kwargs: None)
    vision = SimpleNamespace(ImageEmbedderOptions=lambda **kwargs: kwargs)
    python = SimpleNamespace(BaseOptions=lambda **kwargs: kwargs, vision=vision)
    mp = SimpleNamespace(tasks=SimpleNamespace(python=python))
    monkeypatch.setitem(sys.modules, "mediapipe", mp)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks", mp.tasks)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks.python", python)
    calculated = []

    def generate(_conn, _cursor, paths, *_args):
        calculated.extend(paths)
        return set(paths)

    monkeypatch.setattr(faiss_worker, "_generate_embeddings", generate)
    paths = []
    for name in "ab":
        path = tmp_path / f"{name}.jpg"
        path.write_bytes(name.encode() * 10)
        paths.append(str(path))
    conn = faiss_worker._open_embeddings_db()
    assert faiss_worker._store_embedding_batch(conn, [
        (path, b"vector", 0, faiss_worker._embedding_file_stamp(path))
        for path in paths])
    yield conn, paths, calculated
    conn.close()


def _stamp(conn, path):
    return conn.execute("SELECT stamp FROM embedding_file_states "
                        "WHERE path = ?", (path,)).fetchone()[0]


def _change_ctime(path):
    before = os.stat(path)
    os.chmod(path, before.st_mode ^ 0o100)
    after = os.stat(path)
    assert after.st_ctime_ns != before.st_ctime_ns
    assert after.st_mtime_ns == before.st_mtime_ns


def test_changing_only_the_metadata_keeps_the_vector(vectors):
    conn, (a, b), calculated = vectors
    unchanged = _stamp(conn, b)
    _change_ctime(a)
    assert faiss_worker._refresh_embeddings(conn, [a, b]) == set()
    assert calculated == []
    assert _stamp(conn, a) == faiss_worker._embedding_stamp_text(
        faiss_worker._embedding_file_stamp(a))
    assert _stamp(conn, b) == unchanged
    # The search takes it as current, and another connection too.
    records = faiss_worker._load_current_embeddings(conn, [a, b])
    assert [record[1] for record in records] == [b"vector"] * 2
    with sqlite3.connect(faiss_worker.DB_PATH) as other:
        assert _stamp(other, a) == _stamp(conn, a)


@pytest.mark.parametrize("change", ["date", "size", "inode"])
def test_changing_the_image_discards_the_vector(vectors, change):
    conn, (a, b), calculated = vectors
    before = os.stat(a)
    if change == "date":
        os.utime(a, ns=(before.st_atime_ns, before.st_mtime_ns + 1))
    else:
        path = a if change == "size" else a + ".new"
        with open(path, "wb") as file:
            file.write(b"c" * (11 if change == "size" else 10))
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        if change == "inode":
            os.replace(path, a)
    assert faiss_worker._refresh_embeddings(conn, [a, b]) == {a}
    assert calculated == [a]


def test_an_unreadable_image_is_tried_again_with_other_permissions(vectors):
    conn, (a, b), calculated = vectors
    conn.execute("UPDATE embeddings SET embedding = NULL WHERE path = ?", (a,))
    conn.commit()
    faiss_worker._refresh_embeddings(conn, [a, b])
    assert calculated == []
    _change_ctime(a)
    faiss_worker._refresh_embeddings(conn, [a, b])
    assert calculated == [a]


def test_a_vector_without_stamp_is_calculated_again(vectors):
    conn, (a, b), calculated = vectors
    conn.execute("DELETE FROM embedding_file_states WHERE path = ?", (a,))
    conn.commit()
    faiss_worker._refresh_embeddings(conn, [a, b])
    assert calculated == [a]


def test_stopping_does_not_change_the_stamps(vectors):
    conn, (a, b), _calculated = vectors
    before = _stamp(conn, a)
    _change_ctime(a)
    running = [True]

    class Cursor(sqlite3.Cursor):
        def executemany(self, sql, parameters):
            result = super().executemany(sql, parameters)
            if sql.startswith("UPDATE embedding_file_states"):
                running[0] = False
            return result

    class Connection(sqlite3.Connection):
        def cursor(self, factory=Cursor):
            return super().cursor(factory)

    with sqlite3.connect(faiss_worker.DB_PATH, factory=Connection) as other:
        with pytest.raises(faiss_worker._EmbeddingDatabaseCancelled):
            faiss_worker._refresh_embeddings(
                other, [a, b], is_running_callback=lambda: running[0])
    other.close()
    assert not running[0]
    assert _stamp(conn, a) == before


def test_the_counters_of_deleted_images_are_removed(vectors, tmp_path):
    conn, (a, b), _calculated = vectors
    gone = str(tmp_path / "gone.jpg")
    conn.executemany("INSERT INTO embedding_generations VALUES (?, 2)",
                     [(a,), (b,), (gone,)])
    conn.commit()
    os.unlink(b)  # It had a vector, and the other one no longer had it.
    faiss_worker._refresh_embeddings(conn, [])
    for table in ("embeddings", "embedding_file_states",
                  "embedding_generations"):
        assert conn.execute(f"SELECT path FROM {table}").fetchall() == [(a,)]


def test_the_date_of_the_image_is_not_stored(vectors):
    conn, _paths, _calculated = vectors
    assert conn.execute("SELECT DISTINCT mtime FROM embeddings"
                        ).fetchall() == [(None,)]
