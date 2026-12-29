"""Tests of what makes the similarity vectors be calculated again."""
import os
import sqlite3
import sys
from types import SimpleNamespace

import numpy as np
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


# --- Images changed during the analysis ---

@pytest.fixture
def images(vectors, tmp_path, monkeypatch):
    """Yield three images, the first two alike, and those of each analysis."""
    analyzed = []

    def generate(conn, _cursor, paths, *_args):
        """Give the same vector to the files with the same first byte."""
        analyzed.append(sorted(os.path.basename(path) for path in paths))
        entries = []
        for path in paths:
            vector = np.zeros(faiss_worker._EMBEDDING_DIM, dtype=np.float32)
            with open(path, "rb") as file:
                vector[file.read(1)[0]] = 1
            entries.append((path, vector.tobytes(), 0,
                            faiss_worker._embedding_file_stamp(path)))
        assert faiss_worker._store_embedding_batch(conn, entries)
        return set(paths)

    def without_gpu():
        raise RuntimeError("there is no GPU")

    monkeypatch.setattr(faiss_worker, "_generate_embeddings", generate)
    monkeypatch.setattr(faiss_worker.faiss, "StandardGpuResources", without_gpu,
                        raising=False)
    folder = tmp_path / "images"
    folder.mkdir()
    paths = []
    for name, content in (("1.jpg", b"x"), ("2.jpg", b"xx"), ("3.jpg", b"y")):
        (folder / name).write_bytes(content)
        paths.append(str(folder / name))
    return paths, analyzed


def _meanwhile(monkeypatch, change):
    """Do something once the images have been compared, before the last check.

    Args:
        change (Callable[[int], None]): It takes the number of analyses.
    """
    check = faiss_worker._check_embedding_snapshot
    checks = []

    def changed_check(*args, **kwargs):
        checks.append(1)
        change(len(checks))
        return check(*args, **kwargs)

    monkeypatch.setattr(faiss_worker, "_check_embedding_snapshot", changed_check)
    return checks


def _alike(consumer, paths):
    """Return the names of the images alike, and the errors.

    They are those like the first one in the search of similar images, and
    all of them in the detection of duplicates.
    """
    if consumer == "duplicates":
        try:
            found = faiss_worker.FaissPairSearcher(paths, 90).run()
        except RuntimeError as error:
            return None, [str(error)]
        return sorted(os.path.basename(path) for pair in found
                      for path in pair[:2]), []
    worker = faiss_worker.FAISSSimilarSearchWorker(
        paths[0], 90, "", "", visible_paths=paths)
    results, errors = [], []
    worker.results_found.connect(results.append)
    worker.error.connect(errors.append)
    worker.run()
    if errors:
        assert not results
        return None, errors
    (found,), first = results, [os.path.basename(paths[0])]
    return first + [os.path.basename(path) for path, _similarity in found] \
        if found else [], []


@pytest.mark.parametrize("consumer", ("duplicates", "similar"))
def test_tagging_an_image_does_not_repeat_the_analysis(
        images, monkeypatch, consumer):
    paths, analyzed = images
    checks = _meanwhile(monkeypatch, lambda _turn: _change_ctime(paths[1]))
    assert _alike(consumer, paths) == (["1.jpg", "2.jpg"], [])
    assert (analyzed, len(checks)) == ([["1.jpg", "2.jpg", "3.jpg"]], 1)


@pytest.mark.parametrize("consumer, change, alike, again", (
    ("duplicates", "edit", ["2.jpg", "3.jpg"], [["2.jpg"]]),
    ("duplicates", "delete", [], []),
    ("duplicates", "move", [], []),
    ("similar", "edit", [], [["2.jpg"]]),
    ("similar", "delete", [], []),
    ("similar", "move", [], []),
))
def test_the_analysis_is_repeated_if_an_image_changes(
        images, monkeypatch, consumer, change, alike, again):
    """Only the vectors of the images that changed are calculated again."""
    paths, analyzed = images

    def once(turn):
        if turn > 1:
            return
        if change == "edit":
            with open(paths[1], "wb") as file:
                file.write(b"yyy")
        elif change == "delete":
            os.remove(paths[1])
        else:
            os.rename(paths[1], paths[1] + ".moved.jpg")

    checks = _meanwhile(monkeypatch, once)
    assert _alike(consumer, paths) == (alike, [])
    assert analyzed == [["1.jpg", "2.jpg", "3.jpg"], *again]
    assert len(checks) == 2


@pytest.mark.parametrize("consumer", ("duplicates", "similar"))
def test_the_analysis_ends_if_an_image_does_not_stop_changing(
        images, monkeypatch, consumer):
    paths, _analyzed = images
    monkeypatch.setattr(faiss_worker, "_MAX_RETRIES", 2)

    def write(turn):
        with open(paths[1], "wb") as file:
            file.write(b"x" * (turn + 5))

    checks = _meanwhile(monkeypatch, write)
    alike, (error,) = _alike(consumer, paths)
    assert alike is None
    assert "changed during similarity analysis" in error and paths[1] in error
    assert len(checks) == 3
