import hashlib
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from bagheeraview.core.duplicatecache import (
    DuplicateCache, DuplicateDetector, DuplicateResult,
    duplicate_sort_key, merge_duplicate_results,
)
from bagheeraview.core.constants import (
    DUPLICATE_METHOD_HASH, DUPLICATE_METHOD_AI, DUPLICATE_METHOD_BOTH,
)
from bagheeraview.core.i18n import i18nc


def get_qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _qapp():
    return get_qapp()


def _make_cache(tmp_path):
    get_qapp()
    db_dir = tmp_path / "test_dup_db"
    os.makedirs(db_dir, exist_ok=True)
    with patch("bagheeraview.core.duplicatecache.DUPLICATE_CACHE_PATH",
               str(db_dir)):
        cache = DuplicateCache()
    return cache


def _make_files(tmp_path, names):
    paths = []
    for name in names:
        p = tmp_path / name
        p.write_bytes(b"dummy")
        paths.append(str(p))
    return paths


def _mark_embeddings_current(conn, paths):
    from bagheeraview.core import faiss_worker

    conn.executemany(
        "INSERT INTO embedding_file_states VALUES (?, ?)",
        [(str(path), faiss_worker._embedding_stamp_text(
            faiss_worker._embedding_file_stamp(path))) for path in paths])


def test_merge_duplicate_results_both_methods():
    """A hash record and an AI record for the same pair become 'both'."""
    hash_res = DuplicateResult("/a", "/b", "hash", False, 92, 1,
                               DUPLICATE_METHOD_HASH, None)
    ai_res = DuplicateResult("/a", "/b", None, False, None, 2,
                             DUPLICATE_METHOD_AI, 95)
    merged = merge_duplicate_results(hash_res, ai_res)

    assert merged.method == DUPLICATE_METHOD_BOTH
    assert merged.similarity == 92
    assert merged.ai_similarity == 95


def test_result_sort_key_ordering():
    """Confirmed pairs rank before hash-only and AI-only pairs."""
    both = DuplicateResult("/a", "/b", None, False, 95, 1,
                           DUPLICATE_METHOD_BOTH, 94)
    hash_only = DuplicateResult("/a", "/b", None, False, 95, 1,
                                DUPLICATE_METHOD_HASH, None)
    ai_only = DuplicateResult("/a", "/b", None, False, None, 1,
                              DUPLICATE_METHOD_AI, 93)

    keys = [duplicate_sort_key(both), duplicate_sort_key(hash_only),
            duplicate_sort_key(ai_only)]
    assert keys == sorted(keys, reverse=True)


def test_pending_roundtrip_new_fields(tmp_path):
    """mark_as_pending/get_all_pending_duplicates keep the new metadata."""
    file1, file2 = _make_files(tmp_path, ["f1.png", "f2.png"])
    cache = _make_cache(tmp_path)
    try:
        cache.mark_as_pending(file1, file2, True, similarity=None,
                              method=DUPLICATE_METHOD_AI, ai_similarity=93)
        pending = cache.get_all_pending_duplicates()
        assert len(pending) == 1
        p = pending[0]
        assert p.method == DUPLICATE_METHOD_AI
        assert p.ai_similarity == 93
        assert p.similarity is None
    finally:
        cache.lmdb_close()


def test_pending_merge_same_pair_not_duplicated(tmp_path):
    """The same pair written by both pipelines is stored only once."""
    file1, file2 = _make_files(tmp_path, ["f1.png", "f2.png"])
    cache = _make_cache(tmp_path)
    try:
        cache.mark_as_pending(file1, file2, True, similarity=90)
        cache.mark_as_pending(file1, file2, True, similarity=90,
                              method=DUPLICATE_METHOD_AI, ai_similarity=95)
        pending = cache.get_all_pending_duplicates()
        assert len(pending) == 1
        assert pending[0].method == DUPLICATE_METHOD_BOTH
        assert pending[0].similarity == 90
        assert pending[0].ai_similarity == 95
    finally:
        cache.lmdb_close()


def test_pending_batch_new_fields(tmp_path):
    """mark_as_pending_batch accepts 6-tuples and merges with 4-tuples."""
    file1, file2 = _make_files(tmp_path, ["f1.png", "f2.png"])
    cache = _make_cache(tmp_path)
    try:
        cache.mark_as_pending_batch([(file1, file2, 90, 1234)])
        cache.mark_as_pending_batch(
            [(file1, file2, None, 1235, DUPLICATE_METHOD_AI, 94)])
        pending = cache.get_all_pending_duplicates()
        assert len(pending) == 1
        assert pending[0].method == DUPLICATE_METHOD_BOTH
        assert pending[0].similarity == 90
        assert pending[0].ai_similarity == 94
        assert pending[0].timestamp == 1235
    finally:
        cache.lmdb_close()


def test_pending_legacy_value_parses(tmp_path):
    """Legacy 4-field values are read as hash-only records."""
    file1, file2 = _make_files(tmp_path, ["f1.png", "f2.png"])
    cache = _make_cache(tmp_path)
    try:
        key = cache._get_pair_lmdb_key(file1, file2)
        with cache._lmdb_env.begin(write=True) as txn:
            val = f"{file1}|{file2}|90|1234".encode('utf-8')
            txn.put(key, val, db=cache._pending_db)
        pending = cache.get_all_pending_duplicates()
        assert len(pending) == 1
        assert pending[0].method == DUPLICATE_METHOD_HASH
        assert pending[0].similarity == 90
        assert pending[0].ai_similarity is None
    finally:
        cache.lmdb_close()


def test_legacy_pending_cache_is_preserved_and_rechecked_by_scope(tmp_path):
    file1, file2, file3 = _make_files(tmp_path, ["f1.png", "f2.png", "f3.png"])
    cache = _make_cache(tmp_path)
    try:
        for path, hash_value in ((file1, "0" * 16), (file2, "f" * 16),
                                 (file3, "0" * 16)):
            cache.add_hash_for_path(path, hash_value, os.path.getmtime(path))
        cache.mark_as_pending(file1, file2, similarity=90)
        cache.mark_as_pending(file1, file3, similarity=90)
        cache.set_pending_scan_metadata(90)
        with cache._lmdb_env.begin(write=True) as txn:
            txn.delete(b"__duplicate_pending_schema__")
    finally:
        cache.lmdb_close()

    cache = _make_cache(tmp_path)
    try:
        assert len(cache.get_all_pending_duplicates()) == 2
        assert not cache.is_pending_scan_completed(90)
        assert cache.get_hash_info_for_path(file1, os.path.getmtime(file1))[0] == "0" * 16
        detector = DuplicateDetector([file1, file2], cache, MagicMock(),
                                     color_check=False)
        results = []
        detector.duplicates_found.connect(results.extend)
        detector.run()
        assert results == []
        remaining = cache.get_all_pending_duplicates()
        assert len(remaining) == 1
        assert {str(remaining[0].path1), str(remaining[0].path2)} == {file1, file3}
    finally:
        cache.lmdb_close()

    cache = _make_cache(tmp_path)
    try:
        assert len(cache.get_all_pending_duplicates()) == 1
    finally:
        cache.lmdb_close()


def test_legacy_pending_survives_cancelled_reanalysis(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        cache.mark_as_pending(*paths, similarity=90)
        with cache._lmdb_env.begin(write=True) as txn:
            txn.delete(b"__duplicate_pending_schema__")
    finally:
        cache.lmdb_close()
    cache = _make_cache(tmp_path)
    try:
        detector = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
        original = cache.persistent_bktree_query

        def cancel(*args):
            detector._is_running = False
            return original(*args)

        with patch.object(cache, "persistent_bktree_query", side_effect=cancel):
            detector.run()
        assert len(cache.get_all_pending_duplicates()) == 1
    finally:
        cache.lmdb_close()


def test_legacy_ai_score_survives_hash_only_reanalysis(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        cache.mark_as_pending(*paths, similarity=90, method=DUPLICATE_METHOD_BOTH,
                              ai_similarity=97)
        with cache._lmdb_env.begin(write=True) as txn:
            txn.delete(b"__duplicate_pending_schema__")
    finally:
        cache.lmdb_close()
    cache = _make_cache(tmp_path)
    try:
        detector = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
        detector.run()
        stored = cache.get_all_pending_duplicates()
        assert len(stored) == 1 and stored[0].ai_similarity == 97
        valid = cache.get_all_pending_duplicates(set(paths), include_legacy=False)
        assert len(valid) == 1 and valid[0].ai_similarity is None
        cache.remove_legacy_pending_for_scope(paths, paths)
        stored = cache.get_all_pending_duplicates()
        assert len(stored) == 1 and stored[0].ai_similarity is None
    finally:
        cache.lmdb_close()


def test_previous_incremental_ai_scores_are_rechecked_without_hash_reanalysis(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        first = DuplicateDetector(paths, cache, MagicMock(), ai_enabled=True,
                                  color_check=False)
        first.ai_available = True
        with patch("bagheeraview.core.faiss_worker.FaissPairSearcher") as searcher:
            searcher.return_value.run.return_value = [(paths[0], paths[1], 95)]
            first.run()
        with cache._lmdb_env.begin(write=True) as txn:
            txn.put(b"__duplicate_pending_schema__", b"1")
    finally:
        cache.lmdb_close()

    cache = _make_cache(tmp_path)
    try:
        detector = DuplicateDetector(paths, cache, MagicMock(), ai_enabled=True,
                                     color_check=False)
        detector.ai_available = True
        with patch.object(cache, "persistent_bktree_query") as query, \
                patch("bagheeraview.core.faiss_worker.FaissPairSearcher") as searcher:
            searcher.return_value.run.return_value = []
            searcher.return_value.neighbor_snapshot = {
                "top_k": 10, "neighbors": {path: [] for path in paths}}
            detector.run()
        query.assert_not_called()
        searcher.assert_called_once()
        remaining = cache.get_all_pending_duplicates()
        assert len(remaining) == 1
        assert remaining[0].similarity == 100
        assert remaining[0].ai_similarity is None
        assert not cache.has_unchecked_legacy_ai(paths)
    finally:
        cache.lmdb_close()


@pytest.mark.parametrize("operation", ["chmod", "rename", "mtime"])
def test_ignored_pair_survives_metadata_and_rename(tmp_path, operation):
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        assert cache.mark_as_exception(*paths, similarity=95)
        if operation == "chmod":
            os.chmod(paths[0], os.stat(paths[0]).st_mode ^ 0o100)
        elif operation == "rename":
            moved = str(tmp_path / "moved.png")
            os.rename(paths[0], moved)
            paths[0] = moved
            cache.get_all_exceptions_set(paths)
        else:
            stat = os.stat(paths[0])
            os.utime(paths[0], ns=(stat.st_atime_ns, stat.st_mtime_ns - 1_000_000_000))
        assert cache.is_exception(*paths)
    finally:
        cache.lmdb_close()


def test_pending_symlink_is_available_in_real_path_scan(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    alias = str(tmp_path / "alias.png")
    os.symlink(paths[0], alias)
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        DuplicateDetector(paths, cache, MagicMock(), color_check=False).run()
        cache.mark_as_pending(alias, paths[1], similarity=100)
        assert len(cache.get_all_pending_duplicates(set(paths))) == 1
        detector = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
        results = []
        detector.duplicates_found.connect(results.extend)
        with patch.object(cache, "persistent_bktree_query") as query:
            detector.run()
        query.assert_not_called()
        assert len(results) == 1
    finally:
        cache.lmdb_close()


def test_forced_small_scan_keeps_completed_large_scope(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png", "d.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        DuplicateDetector(paths, cache, MagicMock(), color_check=False).run()
        DuplicateDetector(paths[:1], cache, MagicMock(), color_check=False,
                          force_full=True).run()
        detector = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
        with patch.object(cache, "persistent_bktree_query") as query:
            detector.run()
        query.assert_not_called()
    finally:
        cache.lmdb_close()


def test_pending_loading_text_is_translated(ui_language):
    english = "Loading pending duplicates: image.png"
    for language in ("en", "es", "gl"):
        ui_language(language)
        text = i18nc("@info:status", "Loading pending duplicates: %1", "image.png")
        assert "image.png" in text
        assert (text == english) == (language == "en")


@pytest.mark.parametrize("force_full", [False, True])
def test_changed_image_does_not_restore_stale_pending(tmp_path, force_full):
    paths = [str(tmp_path / name) for name in ("a.png", "b.png")]

    def save_image(path, reverse):
        image = Image.new("RGB", (9, 8))
        image.putdata([((8 - x if reverse else x) * 30,) * 3
                       for _y in range(8) for x in range(9)])
        image.save(path)

    class Pool:
        def maxThreadCount(self):
            return 2

        def start(self, worker):
            worker.run()

    for path in paths:
        save_image(path, False)
    cache = _make_cache(tmp_path)
    pool = SimpleNamespace(get_pool=Pool)

    def scan(force=False):
        detector = DuplicateDetector(paths, cache, pool, threshold=90,
                                     force_full=force, color_check=False)
        results = []
        detector.duplicates_found.connect(results.extend)
        detector.run()
        return results

    try:
        assert len(scan()) == 1
        old_mtime = os.path.getmtime(paths[1])
        save_image(paths[1], True)
        os.utime(paths[1], (old_mtime + 2, old_mtime + 2))
        assert scan(force_full) == []
        assert cache.get_all_pending_duplicates() == []
        assert scan() == []
    finally:
        cache.lmdb_close()


def test_pending_with_replaced_file_identity_is_removed(tmp_path):
    file1, file2 = _make_files(tmp_path, ["f1.png", "f2.png"])
    cache = _make_cache(tmp_path)
    try:
        cache.mark_as_pending(file1, file2, similarity=100)
        replacement = tmp_path / "replacement.png"
        replacement.write_bytes(b"new")
        os.replace(replacement, file2)
        assert cache.get_all_pending_duplicates() == []
        with cache._lmdb_env.begin() as txn:
            assert txn.stat(db=cache._pending_db)["entries"] == 0
    finally:
        cache.lmdb_close()


@pytest.mark.parametrize("include_missing", [False, True])
def test_scoped_pending_load_preserves_unavailable_pairs(tmp_path, include_missing):
    paths = _make_files(tmp_path, ["a.png", "b.png", "offline.png"])
    cache = _make_cache(tmp_path)
    try:
        cache.mark_as_pending(paths[1], paths[2], similarity=100)
        key = cache._get_pair_lmdb_key(paths[1], paths[2])
        os.rename(paths[2], tmp_path / "offline-hidden.png")
        scope = set(paths if include_missing else paths[:2])
        assert cache.get_all_pending_duplicates(scope) == []
        with cache._lmdb_env.begin() as txn:
            assert txn.get(key, db=cache._pending_db) is not None
    finally:
        cache.lmdb_close()


@pytest.mark.parametrize("changed_index", [0, 1])
def test_ignored_pair_expires_on_file_change_and_preserves_other_pairs(
        tmp_path, monkeypatch, changed_index):
    from bagheeraview.core import duplicatecache

    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png"])
    embedding_db = tmp_path / "vectors.db"
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(embedding_db))
    with sqlite3.connect(embedding_db) as conn:
        conn.execute("CREATE TABLE embeddings (path TEXT PRIMARY KEY, mtime REAL, embedding BLOB)")
        conn.executemany("INSERT INTO embeddings VALUES (?, 0, ?)",
                         [(path, b"vector") for path in paths])

    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        cache.mark_as_exception(paths[0], paths[1], similarity=95)
        unchanged_pair = (paths[1 - changed_index], paths[2])
        cache.mark_as_exception(*unchanged_pair, similarity=90)
        cache.set_pending_scan_metadata(90)

        path = paths[changed_index]
        stat = os.stat(path)
        with open(path, "wb") as file:
            file.write(b"changed")
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        ignored = cache.get_all_exceptions()

        assert len(ignored) == 1
        assert {ignored[0].path1, ignored[0].path2} == set(unchanged_pair)
        assert not cache.is_exception(paths[0], paths[1])
        assert cache.is_exception(*unchanged_pair)
        assert cache.is_pending_scan_completed(90)
        assert cache.get_hash_info_for_path(path, os.path.getmtime(path))[0] is None
        assert cache.get_hash_info_for_path(paths[2], os.path.getmtime(paths[2]))[0]
        with sqlite3.connect(embedding_db) as conn:
            remaining = {row[0] for row in conn.execute("SELECT path FROM embeddings")}
        assert remaining == set(paths) - {path}
    finally:
        cache.lmdb_close()


def test_modified_ignored_file_is_reanalysed_with_preserved_mtime(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = [str(tmp_path / name) for name in ("a.png", "b.png")]
    for path in paths:
        Image.new("RGB", (9, 8), "red").save(path)

    class Pool:
        def maxThreadCount(self):
            return 2

        def start(self, worker):
            worker.run()

    cache = _make_cache(tmp_path)
    pool = SimpleNamespace(get_pool=Pool)

    def scan():
        detector = DuplicateDetector(paths, cache, pool, threshold=90,
                                     color_check=False)
        results = []
        detector.duplicates_found.connect(results.extend)
        detector.run()
        return results

    try:
        assert len(scan()) == 1
        cache.mark_as_exception(*paths, similarity=100)
        cache.mark_as_pending(*paths, is_pending=False)
        assert scan() == []
        stat = os.stat(paths[0])
        Image.new("RGB", (9, 8), "blue").save(paths[0])
        os.utime(paths[0], ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert len(scan()) == 1
        assert not cache.is_exception(*paths)
    finally:
        cache.lmdb_close()


def test_legacy_ignored_pair_gets_file_stamps_without_losing_decision(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        cache.mark_as_exception(*paths, similarity=95)
        key = cache._get_pair_lmdb_key(*paths)
        with cache._lmdb_env.begin(write=True) as txn:
            value = txn.get(key, db=cache._exceptions_db)
            txn.put(key, b'|'.join(value.split(b'|')[:4]), db=cache._exceptions_db)
        assert cache.is_exception(*paths)
        with cache._lmdb_env.begin() as txn:
            assert len(txn.get(key, db=cache._exceptions_db).split(b'|')) == 8
        with open(paths[1], "ab") as file:
            file.write(b"changed")
        assert not cache.is_exception(*paths)
    finally:
        cache.lmdb_close()


def test_legacy_ignored_pair_preserved_after_metadata_change(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        cache.mark_as_exception(*paths, similarity=95)
        key = cache._get_pair_lmdb_key(*paths)
        os.chmod(paths[0], os.stat(paths[0]).st_mode ^ 0o100)
        old_time = min(os.stat(path).st_ctime_ns // 1_000_000_000
                       for path in paths) - 1
        with cache._lmdb_env.begin(write=True) as txn:
            value = f"{paths[0]}|{paths[1]}|95|{old_time}".encode()
            txn.put(key, value, db=cache._exceptions_db)
        assert cache.is_exception(*paths)
        with cache._lmdb_env.begin() as txn:
            assert len(txn.get(key, db=cache._exceptions_db).split(b'|')) == 8
    finally:
        cache.lmdb_close()


def test_replaced_legacy_ignored_file_is_removed(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        cache.mark_as_exception(*paths, similarity=95)
        key = cache._get_pair_lmdb_key(*paths)
        with cache._lmdb_env.begin(write=True) as txn:
            value = txn.get(key, db=cache._exceptions_db)
            txn.put(key, b'|'.join(value.split(b'|')[:4]), db=cache._exceptions_db)
        replacement = tmp_path / "replacement.png"
        replacement.write_bytes(b"replacement")
        os.replace(replacement, paths[0])
        assert cache.get_all_exceptions() == []
        with cache._lmdb_env.begin() as txn:
            assert txn.get(key, db=cache._exceptions_db) is None
    finally:
        cache.lmdb_close()


def test_legacy_ignored_pair_without_paths_uses_hash_cache(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        key = cache._get_pair_lmdb_key(*paths)
        with cache._lmdb_env.begin(write=True) as txn:
            txn.put(key, b"legacy", db=cache._exceptions_db)
        assert cache.is_exception(*paths)
        with open(paths[0], "ab") as file:
            file.write(b"changed")
        assert not cache.is_exception(*paths)
    finally:
        cache.lmdb_close()


def test_unavailable_ignored_file_does_not_remove_exception(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        cache.mark_as_exception(*paths, similarity=95)
        key = cache._get_pair_lmdb_key(*paths)
        os.rename(paths[0], tmp_path / "offline.png")
        cache.get_all_exceptions_set()
        with cache._lmdb_env.begin() as txn:
            assert txn.get(key, db=cache._exceptions_db) is not None
    finally:
        cache.lmdb_close()


@pytest.mark.parametrize("kind", ["detector", "ignored_loader"])
def test_stopping_blocked_exception_validation_releases_cache(
        tmp_path, monkeypatch, kind):
    from bagheeraview.core.duplicatecache import IgnoredPairsLoader

    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    assert cache.mark_as_exception(*paths, similarity=95)
    key = cache._get_pair_lmdb_key(*paths)
    entered, release, completed = (threading.Event() for _ in range(3))
    original_stat = os.stat

    def blocked_stat(path, *args, **kwargs):
        if (threading.current_thread().name == "DuplicateExceptionValidation"
                and os.fspath(path) == paths[0]):
            entered.set()
            release.wait(5)
            try:
                return original_stat(path, *args, **kwargs)
            finally:
                completed.set()
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", blocked_stat)
    if kind == "detector":
        worker = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
    else:
        worker = IgnoredPairsLoader(cache)
    closed = False
    stopper = threading.Thread(target=worker.stop)
    worker.start()
    try:
        assert entered.wait(5)
        start = time.monotonic()
        stopper.start()
        stopper.join(2)
        assert not stopper.is_alive()
        assert time.monotonic() - start < 2
        with cache._lmdb_env.begin() as txn:
            assert txn.get(key, db=cache._exceptions_db) is not None
        cache.lmdb_close()
        closed = True
        release.set()
        assert completed.wait(5)
    finally:
        release.set()
        if stopper.ident is not None:
            stopper.join(5)
        if worker.isRunning():
            worker.stop()
        if not closed:
            cache.lmdb_close()


def test_exception_validation_retries_if_cache_changes(tmp_path, monkeypatch):
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    assert cache.mark_as_exception(*paths, similarity=95)
    key = cache._get_pair_lmdb_key(*paths)
    with open(paths[0], "ab") as file:
        file.write(b"changed")
    entered, release = threading.Event(), threading.Event()
    original = DuplicateCache._compute_content_digest.__func__
    first = True

    def blocked_digest(cls, path, stat):
        nonlocal first
        if first:
            first = False
            entered.set()
            if not release.wait(5):
                raise TimeoutError("validation was not released")
        return original(cls, path, stat)

    monkeypatch.setattr(DuplicateCache, "_compute_content_digest",
                        classmethod(blocked_digest))
    monkeypatch.setattr(DuplicateCache, "_content_digest_cache", {})
    errors = []

    def refresh():
        try:
            cache._refresh_exceptions()
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=refresh)
    thread.start()
    try:
        assert entered.wait(5)
        # A newer exception for the modified files must not be deleted using
        # the stale validation result.
        with cache._lmdb_env.begin(write=True) as txn:
            value = txn.get(key, db=cache._exceptions_db)
            txn.delete(key, db=cache._exceptions_db)
        assert cache.mark_as_exception(*paths, similarity=96)
        release.set()
        thread.join(5)
        assert not thread.is_alive()
        assert errors == []
        with cache._lmdb_env.begin() as txn:
            new_value = txn.get(key, db=cache._exceptions_db)
        assert new_value is not None and new_value != value
        assert b"|96|" in new_value
    finally:
        release.set()
        thread.join(5)
        cache.lmdb_close()


def test_stopping_blocked_ignored_pair_listing_releases_cache(tmp_path, monkeypatch):
    from bagheeraview.core.duplicatecache import IgnoredPairsLoader

    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    assert cache.mark_as_exception(*paths, similarity=95)
    entered, release, completed = (threading.Event() for _ in range(3))
    original_exists = os.path.exists

    def blocked_exists(path):
        if threading.current_thread().name == "DuplicateExceptionListing":
            entered.set()
            release.wait(5)
            try:
                return original_exists(path)
            finally:
                completed.set()
        return original_exists(path)

    monkeypatch.setattr(os.path, "exists", blocked_exists)
    worker = IgnoredPairsLoader(cache)
    loaded = []
    worker.loaded.connect(loaded.append)
    closed = False
    worker.start()
    try:
        assert entered.wait(5)
        worker.request_stop()
        assert worker.wait(2000)
        cache.lmdb_close()
        closed = True
        release.set()
        assert completed.wait(5)
        get_qapp().processEvents()
        assert loaded == []
    finally:
        release.set()
        if worker.isRunning():
            worker.stop()
        if not closed:
            cache.lmdb_close()


def test_ignored_pair_listing_retries_after_concurrent_removal(tmp_path, monkeypatch):
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    assert cache.mark_as_exception(*paths, similarity=95)
    key = cache._get_pair_lmdb_key(*paths)
    entered, release = threading.Event(), threading.Event()
    original_exists = os.path.exists
    first = True

    def blocked_exists(path):
        nonlocal first
        if threading.current_thread().name == "DuplicateExceptionListing" and first:
            first = False
            entered.set()
            if not release.wait(5):
                raise TimeoutError("listing was not released")
        return original_exists(path)

    monkeypatch.setattr(os.path, "exists", blocked_exists)
    results, errors = [], []

    def load():
        try:
            results.append(cache.get_all_exceptions(should_stop=lambda: False))
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=load)
    thread.start()
    try:
        assert entered.wait(5)
        with cache._lmdb_env.begin(write=True) as txn:
            txn.delete(key, db=cache._exceptions_db)
        release.set()
        thread.join(5)
        assert not thread.is_alive()
        assert errors == []
        assert results == [[]]
    finally:
        release.set()
        thread.join(5)
        cache.lmdb_close()


def test_stopping_blocked_pending_validation_releases_cache(tmp_path, monkeypatch):
    paths = [str(tmp_path / name) for name in ("a.png", "b.png")]
    for path in paths:
        Image.new("RGB", (16, 16)).save(path)
    cache = _make_cache(tmp_path)
    for path in paths:
        cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
    assert cache.mark_as_pending(*paths, similarity=95)
    entered, release, completed = (threading.Event() for _ in range(3))
    original_samefile = Path.samefile

    def blocked_samefile(path, other):
        if threading.current_thread().name == "DuplicatePendingValidation":
            entered.set()
            release.wait(5)
            try:
                return original_samefile(path, other)
            finally:
                completed.set()
        return original_samefile(path, other)

    monkeypatch.setattr(Path, "samefile", blocked_samefile)
    pool = QThreadPool()
    pool.setMaxThreadCount(2)
    worker = DuplicateDetector(paths, cache, SimpleNamespace(get_pool=lambda: pool),
                               color_check=False)
    results = []
    worker.duplicates_found.connect(results.append)
    stopper = threading.Thread(target=worker.stop)
    closed = False
    worker.start()
    try:
        assert entered.wait(5)
        stopper.start()
        stopper.join(2)
        assert not stopper.is_alive()
        assert pool.waitForDone(2000)
        cache.lmdb_close()
        closed = True
        release.set()
        assert completed.wait(5)
        get_qapp().processEvents()
        assert results == []
    finally:
        release.set()
        if stopper.ident is not None:
            stopper.join(5)
        if worker.isRunning():
            worker.stop()
        assert pool.waitForDone(5000)
        if not closed:
            cache.lmdb_close()


def test_pending_validation_retries_after_concurrent_update(tmp_path, monkeypatch):
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    assert cache.mark_as_pending(*paths, similarity=90)
    entered, release = threading.Event(), threading.Event()
    original_samefile = Path.samefile
    first = True

    def blocked_samefile(path, other):
        nonlocal first
        if threading.current_thread().name == "DuplicatePendingValidation" and first:
            first = False
            entered.set()
            if not release.wait(5):
                raise TimeoutError("validation was not released")
        return original_samefile(path, other)

    monkeypatch.setattr(Path, "samefile", blocked_samefile)
    results, errors = [], []

    def load():
        try:
            results.append(cache.get_all_pending_duplicates(
                refresh_exceptions=False, should_stop=lambda: False))
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=load)
    thread.start()
    try:
        assert entered.wait(5)
        assert cache.mark_as_pending(*paths, similarity=99)
        release.set()
        thread.join(5)
        assert not thread.is_alive()
        assert errors == []
        assert [pair.similarity for pair in results[0]] == [99]
    finally:
        release.set()
        thread.join(5)
        cache.lmdb_close()


def test_replaced_ignored_file_removes_original_exception_key(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        cache.mark_as_exception(*paths, similarity=95)
        old_key = cache._get_pair_lmdb_key(*paths)
        replacement = tmp_path / "replacement.png"
        replacement.write_bytes(b"new")
        os.replace(replacement, paths[0])
        assert cache.get_all_exceptions() == []
        with cache._lmdb_env.begin() as txn:
            assert txn.get(old_key, db=cache._exceptions_db) is None
    finally:
        cache.lmdb_close()


def test_embedding_invalidation_failure_preserves_ignored_pair(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    embedding_db = tmp_path / "vectors.db"
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(embedding_db))
    with sqlite3.connect(embedding_db) as conn:
        conn.execute("CREATE TABLE unrelated (id INTEGER)")
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        cache.mark_as_exception(*paths, similarity=95)
        key = cache._get_pair_lmdb_key(*paths)
        with open(paths[0], "ab") as file:
            file.write(b"changed")
        with pytest.raises(sqlite3.OperationalError):
            cache.get_all_exceptions_set()
        with cache._lmdb_env.begin() as txn:
            assert txn.get(key, db=cache._exceptions_db) is not None
    finally:
        cache.lmdb_close()


def test_locked_embedding_db_does_not_lock_lmdb_and_can_be_cancelled(
        tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache
    from bagheeraview.core.duplicatecache import IgnoredPairsLoader

    embedding_db = tmp_path / "vectors.db"
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(embedding_db))
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    holder = sqlite3.connect(embedding_db)
    holder.execute("CREATE TABLE embeddings (path TEXT PRIMARY KEY, embedding BLOB)")
    holder.execute("INSERT INTO embeddings VALUES (?, ?)", (paths[0], b"old"))
    holder.commit()
    holder.execute("BEGIN IMMEDIATE")
    cache = _make_cache(tmp_path)
    assert cache.mark_as_exception(*paths, similarity=95)
    key = cache._get_pair_lmdb_key(*paths)
    with open(paths[0], "ab") as file:
        file.write(b"changed")

    attempted = threading.Event()
    connect = sqlite3.connect

    class TracedConnection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if sql == "BEGIN IMMEDIATE":
                attempted.set()
            return super().execute(sql, parameters)

    def traced_connect(*args, **kwargs):
        return connect(*args, factory=TracedConnection, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", traced_connect)
    worker = IgnoredPairsLoader(cache)
    results = []
    worker.loaded.connect(results.append)
    read_finished = threading.Event()
    read_thread = threading.Thread(
        target=lambda: (cache.get_hashed_paths(), read_finished.set()))
    worker.start()
    try:
        assert attempted.wait(5)
        read_thread.start()
        assert read_finished.wait(2)
        worker.request_stop()
        assert worker.wait(2000)
        assert results == []
        with cache._lmdb_env.begin() as txn:
            assert txn.get(key, db=cache._exceptions_db) is not None
        assert holder.execute("SELECT embedding FROM embeddings WHERE path = ?",
                              (paths[0],)).fetchone() == (b"old",)
    finally:
        holder.rollback()
        holder.close()
        worker.request_stop()
        assert worker.wait(5000)
        if read_thread.ident is not None:
            read_thread.join(5)
        cache.lmdb_close()


def test_cancelled_embedding_invalidation_rolls_back_all_batches(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    embedding_db = tmp_path / "vectors.db"
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(embedding_db))
    paths = [f"/photo-{i}.jpg" for i in range(501)]
    with sqlite3.connect(embedding_db) as conn:
        conn.execute("CREATE TABLE embeddings (path TEXT PRIMARY KEY)")
        conn.executemany("INSERT INTO embeddings VALUES (?)", [(p,) for p in paths])
    entered, release, stop = (threading.Event() for _ in range(3))
    connect = sqlite3.connect

    class TracedConnection(sqlite3.Connection):
        def executemany(self, sql, parameters):
            result = super().executemany(sql, parameters)
            if sql.startswith("DELETE FROM embeddings"):
                entered.set()
                release.wait(5)
            return result

    monkeypatch.setattr(sqlite3, "connect",
                        lambda *args, **kwargs: connect(
                            *args, factory=TracedConnection, **kwargs))
    results = []
    thread = threading.Thread(target=lambda: results.append(
        duplicatecache._invalidate_embeddings(paths, stop.is_set)))
    thread.start()
    try:
        assert entered.wait(5)
        stop.set()
        release.set()
        thread.join(5)
        assert not thread.is_alive()
        assert results == [False]
        with connect(embedding_db) as conn:
            assert conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0] == 501
            table = conn.execute(
                "SELECT name FROM sqlite_master WHERE name = 'embedding_generations'"
            ).fetchone()
            if table:
                assert conn.execute(
                    "SELECT COUNT(*) FROM embedding_generations").fetchone()[0] == 0
    finally:
        stop.set()
        release.set()
        thread.join(5)


def test_stopping_detector_waiting_for_embedding_db_preserves_scan(
        tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    embedding_db = tmp_path / "vectors.db"
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(embedding_db))
    path = str(tmp_path / "image.png")
    Image.new("RGB", (16, 16), "red").save(path)
    holder = sqlite3.connect(embedding_db)
    holder.execute("CREATE TABLE embeddings (path TEXT PRIMARY KEY, embedding BLOB)")
    holder.execute("INSERT INTO embeddings VALUES (?, ?)", (path, b"old"))
    holder.commit()
    cache = _make_cache(tmp_path)
    pool = QThreadPool()
    pool.setMaxThreadCount(1)
    manager = SimpleNamespace(get_pool=lambda: pool)
    first = DuplicateDetector([path], cache, manager, color_check=False)
    first.run()
    previous = cache.get_completed_scan_snapshot(90, None)
    assert previous[1] is not None
    Image.new("RGB", (24, 24), "blue").save(path)
    holder.execute("BEGIN IMMEDIATE")

    attempted = threading.Event()
    connect = sqlite3.connect

    class TracedConnection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if sql == "BEGIN IMMEDIATE":
                attempted.set()
            return super().execute(sql, parameters)

    monkeypatch.setattr(sqlite3, "connect",
                        lambda *args, **kwargs: connect(
                            *args, factory=TracedConnection, **kwargs))
    worker = DuplicateDetector([path], cache, manager, color_check=False)
    results = []
    worker.duplicates_found.connect(results.append)
    stopper = threading.Thread(target=worker.stop)
    worker.start()
    try:
        assert attempted.wait(5)
        stopper.start()
        stopper.join(2)
        assert not stopper.is_alive()
        assert cache.get_completed_scan_snapshot(90, None) == previous
        get_qapp().processEvents()
        assert results == []
        assert holder.execute("SELECT embedding FROM embeddings WHERE path = ?",
                              (path,)).fetchone() == (b"old",)
    finally:
        holder.rollback()
        holder.close()
        if stopper.ident is not None:
            stopper.join(5)
        if worker.isRunning():
            worker.stop()
        assert pool.waitForDone(5000)
        cache.lmdb_close()


def test_exception_changed_during_embedding_invalidation_is_rechecked(
        tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    embedding_db = tmp_path / "vectors.db"
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(embedding_db))
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    with sqlite3.connect(embedding_db) as conn:
        conn.execute("CREATE TABLE embeddings (path TEXT PRIMARY KEY, embedding BLOB)")
        conn.execute("INSERT INTO embeddings VALUES (?, ?)", (paths[0], b"old"))
    cache = _make_cache(tmp_path)
    assert cache.mark_as_exception(*paths, similarity=95)
    with open(paths[0], "ab") as file:
        file.write(b"changed")
    entered, release = threading.Event(), threading.Event()
    invalidate = duplicatecache._invalidate_embeddings

    def blocked_invalidate(changed_paths, should_stop=None):
        result = invalidate(changed_paths, should_stop)
        entered.set()
        if not release.wait(5):
            raise TimeoutError("invalidation was not released")
        return result

    monkeypatch.setattr(duplicatecache, "_invalidate_embeddings", blocked_invalidate)
    errors = []

    def refresh():
        try:
            cache._refresh_exceptions()
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=refresh)
    thread.start()
    try:
        assert entered.wait(5)
        assert cache.mark_as_exception(*paths, similarity=96)
        release.set()
        thread.join(5)
        assert not thread.is_alive()
        assert errors == []
        assert cache.is_exception(*paths)
        with sqlite3.connect(embedding_db) as conn:
            assert conn.execute("SELECT * FROM embeddings").fetchall() == []
    finally:
        release.set()
        thread.join(5)
        cache.lmdb_close()


def test_embedding_invalidation_failure_finishes_detection_with_error(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    embedding_db = tmp_path / "vectors.db"
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH", str(embedding_db))
    with sqlite3.connect(embedding_db) as conn:
        conn.execute("CREATE TABLE unrelated (id INTEGER)")
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        assert cache.mark_as_exception(*paths, similarity=95)
        key = cache._get_pair_lmdb_key(*paths)
        with open(paths[0], "ab") as file:
            file.write(b"changed")
        detector = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
        errors, finished, results = [], [], []
        detector.detection_failed.connect(errors.append)
        detector.detection_finished.connect(lambda: finished.append(True))
        detector.duplicates_found.connect(results.append)
        detector.run()
        assert errors and "embeddings" in errors[0]
        assert finished == [True]
        assert not results
        with cache._lmdb_env.begin() as txn:
            assert txn.get(key, db=cache._exceptions_db) is not None
    finally:
        cache.lmdb_close()


def test_review_ignored_reports_cache_failure():
    """The pairs are read by a thread; its failure is reported to the user."""
    from PySide6.QtCore import Qt
    from bagheeraview.core.app import MainWindow
    from bagheeraview.core.duplicatecache import IgnoredPairsLoader

    cache = MagicMock()
    cache.get_all_exceptions.side_effect = sqlite3.OperationalError(
        "invalid embeddings")
    loader = IgnoredPairsLoader(cache)
    failures = []
    loader.failed.connect(failures.append, Qt.DirectConnection)
    loader.start()
    assert loader.wait(5000)
    assert failures and "invalid embeddings" in failures[0]

    window = MagicMock(_is_shutting_down=False)
    with patch("bagheeraview.core.app.QMessageBox.warning") as warning:
        MainWindow._on_ignored_pairs_failed(window, failures[0])
    assert "invalid embeddings" in warning.call_args.args[2]


def test_review_ignored_reads_the_pairs_off_the_interface_thread(tmp_path):
    import threading

    from PySide6.QtCore import Qt
    from bagheeraview.core.duplicatecache import IgnoredPairsLoader

    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        assert cache.mark_as_exception(*paths, similarity=95)
        readers = []
        real = cache.get_all_exceptions

        def get_all_exceptions(**kwargs):
            readers.append(threading.current_thread())
            return real(**kwargs)

        cache.get_all_exceptions = get_all_exceptions
        loader = IgnoredPairsLoader(cache)
        loaded = []
        loader.loaded.connect(loaded.append, Qt.DirectConnection)
        loader.start()
        assert loader.wait(5000)
        assert readers and readers[0] is not threading.main_thread()
        assert [{str(d.path1), str(d.path2)} for d in loaded[0]] == [set(paths)]

        # A stop request ends the validation early and reports nothing.
        stopped = IgnoredPairsLoader(cache)
        stopped.request_stop()
        loaded.clear()
        stopped.loaded.connect(loaded.append, Qt.DirectConnection)
        stopped.start()
        assert stopped.wait(5000)
        assert loaded == []
    finally:
        cache.lmdb_close()


def test_failed_detection_reports_error_instead_of_success():
    from bagheeraview.core.app import MainWindow

    window = MagicMock()
    window._duplicate_detection_error = "invalid embeddings"
    with patch("bagheeraview.core.app.QMessageBox.warning") as warning:
        MainWindow.on_duplicate_detection_finished(window)
    assert "invalid embeddings" in warning.call_args.args[2]
    window.status_lbl.setText.assert_called_once_with(i18nc("@info", "Error"))
    window.progress_bar.setValue.assert_not_called()
    assert window.duplicate_detector is None


def test_failed_ignore_keeps_pair_visible():
    from bagheeraview.core.duplicatedialog import DuplicateManagerDialog

    dup = DuplicateResult("a", "b", None, False, 95, 1)
    dialog = MagicMock()
    dialog.duplicates = [dup]
    dialog._undo_history = []
    dialog._ignored_scores = {}
    dialog.table_widget.currentRow.return_value = 0
    dialog._store_ignored.side_effect = \
        lambda d: DuplicateManagerDialog._store_ignored(dialog, d)
    dialog.cache.mark_as_exception.return_value = False
    with patch("bagheeraview.core.duplicatedialog.QMessageBox.warning") as warning:
        assert not DuplicateManagerDialog._ignore_pairs(dialog, [0])
    warning.assert_called_once()
    assert dialog.duplicates == [dup]
    dialog._push_undo.assert_not_called()
    dialog.cache.mark_as_pending.assert_not_called()
    dialog._reselect_after_change.assert_not_called()


def test_moved_and_modified_ignored_file_is_reanalysed(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = [str(tmp_path / name) for name in ("a.png", "b.png")]
    for path in paths:
        Image.new("RGB", (9, 8), "red").save(path)

    class Pool:
        def maxThreadCount(self):
            return 2

        def start(self, worker):
            worker.run()

    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        cache.mark_as_exception(*paths, similarity=100)
        moved = str(tmp_path / "moved.png")
        os.rename(paths[0], moved)
        stat = os.stat(moved)
        Image.new("RGB", (9, 8), "blue").save(moved)
        os.utime(moved, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        detector = DuplicateDetector([moved, paths[1]], cache,
                                     SimpleNamespace(get_pool=Pool),
                                     threshold=90, color_check=False)
        results = []
        detector.duplicates_found.connect(results.extend)
        detector.run()
        assert len(results) == 1
        assert not cache.is_exception(moved, paths[1])
    finally:
        cache.lmdb_close()


def test_changed_file_discards_previous_scores_but_keeps_other_pairs(tmp_path):
    paths = [str(tmp_path / f"{index}.png") for index in range(4)]
    for path in paths:
        Image.new("RGB", (9, 8), "red").save(path)

    class Pool:
        def maxThreadCount(self):
            return 2

        def start(self, worker):
            worker.run()

    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        cache.mark_as_pending(paths[0], paths[1], similarity=100,
                              ai_similarity=99)
        cache.mark_as_pending(paths[2], paths[3], similarity=95)
        old_mtime = os.path.getmtime(paths[0])
        os.utime(paths[0], (old_mtime + 2, old_mtime + 2))
        detector = DuplicateDetector(paths[:2], cache,
                                     SimpleNamespace(get_pool=Pool),
                                     threshold=90, color_check=False)
        detector.run()
        pending = cache.get_all_pending_duplicates()
        changed_pair = next(p for p in pending if str(p.path1) in paths[:2]
                            and str(p.path2) in paths[:2])
        assert changed_pair.method == DUPLICATE_METHOD_HASH
        assert changed_pair.ai_similarity is None
        assert any({str(p.path1), str(p.path2)} == set(paths[2:])
                   for p in pending)
    finally:
        cache.lmdb_close()


def test_legacy_scan_metadata_is_rechecked(tmp_path):
    cache = _make_cache(tmp_path)
    try:
        for value in (b"90", b"90|", b"90|80|2"):
            with cache._lmdb_env.begin(write=True) as txn:
                txn.put(b"__scan_completed_threshold__", value,
                        db=cache._pending_db)
            assert not cache.is_pending_scan_completed(90)
            assert not cache.is_pending_scan_completed(90, 80)

        cache.set_pending_scan_metadata(90, 80)
        assert cache.is_pending_scan_completed(90)
        assert cache.is_pending_scan_completed(90, 80)
        assert not cache.is_pending_scan_completed(90, 85)
    finally:
        cache.lmdb_close()


def test_completed_scan_loads_pending_without_comparing_or_returning_ignored(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        cache.mark_as_exception(paths[0], paths[1], similarity=100)

        def detector():
            return DuplicateDetector(paths, cache, MagicMock(), threshold=90,
                                     color_check=False, ai_enabled=True)

        first = detector()
        with patch.object(first, "_run_ai_phase"):
            first.run()

        second = detector()
        results, messages = [], []
        second.duplicates_found.connect(results.extend)
        second.progress_update.connect(lambda _c, _t, message: messages.append(message))
        with patch.object(cache, "persistent_bktree_query") as query, \
                patch.object(second, "_run_ai_phase") as ai_phase:
            second.run()

        assert len(results) == 2
        assert all({result.path1, result.path2} != set(paths[:2]) for result in results)
        query.assert_not_called()
        ai_phase.assert_not_called()
        assert any(message.startswith(i18nc("@info:status", "Loading pending duplicates: %1").split(
            "%1")[0]) for message in messages)
        assert not any(message.startswith(i18nc("@info:status", "Analyzing %1").split(
            "%1")[0]) for message in messages)
    finally:
        cache.lmdb_close()


def test_scope_changes_only_compare_new_or_modified_files(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = [str(tmp_path / f"{index}.png") for index in range(3)]
    for path in paths:
        Image.new("RGB", (9, 8), "red").save(path)

    class Pool:
        def maxThreadCount(self):
            return 2

        def start(self, worker):
            worker.run()

    cache = _make_cache(tmp_path)
    pool = SimpleNamespace(get_pool=Pool)

    def scan(selected):
        worker = DuplicateDetector(selected, cache, pool, threshold=90,
                                   color_check=False)
        results = []
        worker.duplicates_found.connect(results.extend)
        with patch.object(cache, "persistent_bktree_query",
                          wraps=cache.persistent_bktree_query) as query:
            worker.run()
        return results, query.call_count

    try:
        # The third file already has a cached hash from another search.
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        assert scan(paths[:2])[1] == 2
        cache.lmdb_close()
        cache = _make_cache(tmp_path)
        results, calls = scan(paths)
        assert calls == 1
        assert len(results) == 3
        assert scan(paths[1:])[1] == 0
        results, calls = scan(paths)
        assert calls == 0
        assert len(results) == 3

        with sqlite3.connect(duplicatecache.FAISS_EMBEDDINGS_DB_PATH) as conn:
            conn.execute("CREATE TABLE embeddings (path TEXT PRIMARY KEY, mtime REAL, embedding BLOB)")
            conn.executemany("INSERT INTO embeddings VALUES (?, 0, ?)",
                             [(path, b"vector") for path in paths])
        old_stat = os.stat(paths[1])
        Image.new("RGB", (9, 8), "blue").save(paths[1])
        os.utime(paths[1], ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns))
        # Another search may refresh the shared hash before duplicate detection.
        cache.add_hash_for_path(paths[1], "0" * 16, os.path.getmtime(paths[1]))
        results, calls = scan(paths)
        assert calls == 1
        assert len(results) == 3
        with sqlite3.connect(duplicatecache.FAISS_EMBEDDINGS_DB_PATH) as conn:
            remaining = {row[0] for row in conn.execute("SELECT path FROM embeddings")}
        assert remaining == {paths[0], paths[2]}
        assert scan(paths)[1] == 0
    finally:
        cache.lmdb_close()


def test_full_scan_survives_smaller_search_and_rechecks_modified_file(
        tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = [str(tmp_path / f"{index}.png") for index in range(3)]
    for path in paths:
        Image.new("RGB", (9, 8), "red").save(path)

    class Pool:
        def maxThreadCount(self):
            return 2

        def start(self, worker):
            worker.run()

    cache = _make_cache(tmp_path)
    pool = SimpleNamespace(get_pool=Pool)

    def scan(selected):
        worker = DuplicateDetector(selected, cache, pool, threshold=90,
                                   color_check=False)
        results = []
        worker.duplicates_found.connect(results.extend)
        with patch.object(cache, "persistent_bktree_query",
                          wraps=cache.persistent_bktree_query) as query:
            worker.run()
        return results, query.call_count

    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        assert scan(paths)[1] == 3
        Image.new("RGB", (9, 8), "blue").save(paths[0])
        assert scan(paths[:2])[1] == 1
        cache.lmdb_close()
        cache = _make_cache(tmp_path)
        results, calls = scan(paths)
        assert calls == 1
        assert len(results) == 3
        assert scan(paths)[1] == 0
    finally:
        cache.lmdb_close()


def test_full_scan_rechecks_file_unavailable_during_smaller_search(tmp_path):
    from bagheeraview.core import duplicatecache

    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png"])
    cache = _make_cache(tmp_path)
    original_stat = os.stat
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        DuplicateDetector(paths, cache, MagicMock(), color_check=False).run()

        def sometimes_unavailable(path, *args, **kwargs):
            if os.fspath(path) == paths[1]:
                raise FileNotFoundError(path)
            return original_stat(path, *args, **kwargs)

        smaller = DuplicateDetector(paths[:2], cache, MagicMock(), color_check=False)
        with patch.object(duplicatecache.os, "stat", side_effect=sometimes_unavailable):
            smaller.run()
        full = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
        results = []
        full.duplicates_found.connect(results.extend)
        with patch.object(cache, "persistent_bktree_query",
                          wraps=cache.persistent_bktree_query) as query:
            full.run()
        assert query.call_count == 1
        assert len(results) == 3
    finally:
        cache.lmdb_close()


def test_smaller_search_with_new_file_preserves_full_scan_and_ignored_pairs(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png", "new.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        cache.mark_as_exception(paths[1], paths[2], similarity=100)
        DuplicateDetector(paths[:3], cache, MagicMock(), color_check=False).run()
        smaller = DuplicateDetector([paths[0], paths[3]], cache, MagicMock(),
                                    color_check=False)
        with patch.object(cache, "persistent_bktree_query",
                          wraps=cache.persistent_bktree_query) as query:
            smaller.run()
        assert query.call_count == 1

        full = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
        results = []
        full.duplicates_found.connect(results.extend)
        with patch.object(cache, "persistent_bktree_query",
                          wraps=cache.persistent_bktree_query) as query:
            full.run()
        assert query.call_count == 1
        assert len(results) == 5
        assert all({result.path1, result.path2} != set(paths[1:3])
                   for result in results)
    finally:
        cache.lmdb_close()


def test_switching_to_smaller_scope_does_not_repeat_ai_on_return(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        full = DuplicateDetector(paths, cache, MagicMock(), color_check=False,
                                 ai_enabled=True)
        with patch.object(full, "_run_ai_phase"):
            full.run()
        smaller = DuplicateDetector(paths[:2], cache, MagicMock(),
                                    color_check=False, ai_enabled=True)
        with patch.object(smaller, "_run_ai_phase") as ai:
            smaller.run()
        ai.assert_not_called()
        again = DuplicateDetector(paths, cache, MagicMock(), color_check=False,
                                  ai_enabled=True)
        with patch.object(cache, "persistent_bktree_query") as query, \
                patch.object(again, "_run_ai_phase") as ai:
            again.run()
        query.assert_not_called()
        ai.assert_not_called()
    finally:
        cache.lmdb_close()


def test_existing_completion_marker_is_upgraded_without_reanalysis(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        DuplicateDetector(paths[:2], cache, MagicMock(), color_check=False).run()
        with cache._lmdb_env.begin(write=True) as txn:
            txn.delete(b"__scan_completed_paths__", db=cache._pending_db)
        repeat = DuplicateDetector(paths[:2], cache, MagicMock(), color_check=False)
        with patch.object(cache, "persistent_bktree_query") as query:
            repeat.run()
        query.assert_not_called()
        assert cache.get_completed_scan_snapshot(90)[0] is not None
        expanded = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
        results = []
        expanded.duplicates_found.connect(results.extend)
        with patch.object(cache, "persistent_bktree_query",
                          wraps=cache.persistent_bktree_query) as query:
            expanded.run()
        assert query.call_count == 1
        assert len(results) == 3
    finally:
        cache.lmdb_close()


def test_newly_included_file_rechecks_pending_from_an_older_scope(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png", "outside.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        cache.mark_as_pending(paths[0], paths[1], similarity=100)
        cache.mark_as_pending(paths[0], paths[2], similarity=100)
        DuplicateDetector([paths[1]], cache, MagicMock(), color_check=False).run()
        # A separate search can update A's cached hash while it is out of scope.
        cache.add_hash_for_path(paths[0], "f" * 16, os.path.getmtime(paths[0]))

        detector = DuplicateDetector(paths[:2], cache, MagicMock(), color_check=False)
        results = []
        detector.duplicates_found.connect(results.extend)
        with patch.object(cache, "persistent_bktree_query",
                          wraps=cache.persistent_bktree_query) as query:
            detector.run()
        assert query.call_count == 1
        assert results == []
        pending = cache.get_all_pending_duplicates()
        assert len(pending) == 1
        assert {str(pending[0].path1), str(pending[0].path2)} == {
            paths[0], paths[2]}
    finally:
        cache.lmdb_close()


def test_changed_ignored_file_only_rechecks_that_file(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = [str(tmp_path / f"{index}.png") for index in range(3)]
    for path in paths:
        Image.new("RGB", (9, 8), "red").save(path)

    class Pool:
        def maxThreadCount(self):
            return 2

        def start(self, worker):
            worker.run()

    cache = _make_cache(tmp_path)
    pool = SimpleNamespace(get_pool=Pool)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        DuplicateDetector(paths, cache, pool, color_check=False).run()
        cache.mark_as_exception(paths[0], paths[1], similarity=100)
        cache.mark_as_pending(paths[0], paths[1], False)
        Image.new("RGB", (9, 8), "blue").save(paths[0])

        detector = DuplicateDetector(paths, cache, pool, color_check=False)
        results = []
        detector.duplicates_found.connect(results.extend)
        with patch.object(cache, "persistent_bktree_query",
                          wraps=cache.persistent_bktree_query) as query:
            detector.run()
        assert query.call_count == 1
        assert len(results) == 3
        assert not cache.is_exception(paths[0], paths[1])
    finally:
        cache.lmdb_close()


def test_cancelled_incremental_scan_retries_new_pairs(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        DuplicateDetector(paths[:2], cache, MagicMock(), color_check=False).run()
        detector = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
        original_query = cache.persistent_bktree_query

        def cancel(*args):
            detector._is_running = False
            return original_query(*args)

        with patch.object(cache, "persistent_bktree_query", side_effect=cancel):
            detector.run()
        # The previous record is kept; the interrupted file is still new.
        snapshot_paths = cache.get_completed_scan_snapshot(90)[0]
        assert snapshot_paths is not None and len(snapshot_paths) == 2

        retry = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
        results = []
        retry.duplicates_found.connect(results.extend)
        retry.run()
        assert len(results) == 3

        again = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
        with patch.object(cache, "persistent_bktree_query") as query:
            again.run()
        query.assert_not_called()
    finally:
        cache.lmdb_close()


def test_failed_incremental_scan_does_not_leave_completed_marker(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        DuplicateDetector(paths[:2], cache, MagicMock(), color_check=False).run()
        detector = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
        errors = []
        finished = []
        detector.detection_failed.connect(errors.append)
        detector.detection_finished.connect(lambda: finished.append(True))
        with patch.object(cache, "persistent_bktree_query",
                          side_effect=RuntimeError("comparison failed")):
            # Unexpected errors must reach the GUI instead of killing the
            # thread silently.
            detector.run()
        assert errors == ["comparison failed"]
        assert finished == [True]
        # Only the previous, smaller scan remains recorded as completed.
        assert len(cache.get_completed_scan_snapshot(90)[0]) == 2
        retry = DuplicateDetector(paths, cache, MagicMock(), color_check=False)
        results = []
        retry.duplicates_found.connect(results.extend)
        retry.run()
        assert len(results) == 3
    finally:
        cache.lmdb_close()


@pytest.mark.parametrize("phase", ["hash_collection", "comparison"])
def test_cancelled_scan_rechecks_all_files_and_preserves_pending(tmp_path, phase):
    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png",
                                   "outside1.png", "outside2.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths[:3]:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        cache.mark_as_pending(paths[3], paths[4], similarity=95)
        cache.set_pending_scan_metadata(90)
        detector = DuplicateDetector(paths[:3], cache, MagicMock(),
                                     threshold=90, force_full=True,
                                     color_check=False)
        results = []
        detector.duplicates_found.connect(results.append)
        method = ("get_hash_infos_for_files" if phase == "hash_collection"
                  else "persistent_bktree_query")
        original = getattr(cache, method)

        def cancel(*args, **kwargs):
            result = original(*args, **kwargs)
            detector._is_running = False
            return result

        with patch.object(cache, method, side_effect=cancel):
            detector.run()

        assert not results
        assert not cache.is_pending_scan_completed(90)
        assert any({str(p.path1), str(p.path2)} == set(paths[3:])
                   for p in cache.get_all_pending_duplicates())

        retry = DuplicateDetector(paths[:3], cache, MagicMock(),
                                  threshold=90, color_check=False)
        retried_results = []
        retry.duplicates_found.connect(retried_results.extend)
        with patch.object(cache, "persistent_bktree_query",
                          wraps=cache.persistent_bktree_query) as query:
            retry.run()
        assert query.call_count == 3
        assert len(retried_results) == 3
        assert cache.is_pending_scan_completed(90)
    finally:
        cache.lmdb_close()


def test_cancelled_ai_phase_retries_ai_search(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    try:
        for path, value in zip(paths, ("0" * 16, "f" * 16)):
            cache.add_hash_for_path(path, value, os.path.getmtime(path))
        cache.set_pending_scan_metadata(90, 90)
        detector = DuplicateDetector(paths, cache, MagicMock(), threshold=90,
                                     force_full=True, ai_enabled=True,
                                     ai_threshold=90)
        detector.ai_available = True
        results = []
        detector.duplicates_found.connect(results.append)
        with patch.object(detector, "_run_ai_phase",
                          side_effect=lambda *_, **_kwargs: setattr(
                              detector, "_is_running", False)):
            detector.run()
        assert not results
        assert not cache.is_pending_scan_completed(90, 90)

        retry = DuplicateDetector(paths, cache, MagicMock(), threshold=90,
                                  ai_enabled=True, ai_threshold=90)
        retry.ai_available = True
        retried_results = []
        retry.duplicates_found.connect(retried_results.extend)
        with patch("bagheeraview.core.faiss_worker.FaissPairSearcher") as searcher:
            searcher.return_value.run.return_value = [(paths[0], paths[1], 95)]
            retry.run()
        assert len(retried_results) == 1
        assert retried_results[0].method == DUPLICATE_METHOD_AI
        assert cache.is_pending_scan_completed(90, 90)
    finally:
        cache.lmdb_close()


def test_cancelled_scan_rechecks_scope_after_smaller_scan(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        cancelled = DuplicateDetector(paths, cache, MagicMock(),
                                      threshold=90, color_check=False)
        original_query = cache.persistent_bktree_query

        def cancel(*args):
            cancelled._is_running = False
            return original_query(*args)

        with patch.object(cache, "persistent_bktree_query", side_effect=cancel):
            cancelled.run()

        smaller_scan = DuplicateDetector(paths[:1], cache, MagicMock(),
                                         threshold=90, color_check=False)
        smaller_scan.run()

        retry = DuplicateDetector(paths, cache, MagicMock(), threshold=90,
                                  color_check=False)
        results = []
        retry.duplicates_found.connect(results.extend)
        retry.run()
        assert len(results) == 3
    finally:
        cache.lmdb_close()


def test_stop_invalidates_marker_written_while_waiting(tmp_path):
    cache = _make_cache(tmp_path)
    try:
        detector = DuplicateDetector([], cache, MagicMock())
        with patch.object(detector, "wait",
                          side_effect=lambda: cache.set_pending_scan_metadata(90)):
            detector.stop()
        assert not cache.is_pending_scan_completed(90)
    finally:
        cache.lmdb_close()


def test_stopping_running_detector_allows_complete_retry(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    cache = _make_cache(tmp_path)
    entered = threading.Event()
    release = threading.Event()
    timer = None
    detector = None
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        cache.set_pending_scan_metadata(90)
        detector = DuplicateDetector(paths, cache, MagicMock(), threshold=90,
                                     force_full=True, color_check=False)
        original_query = cache.persistent_bktree_query

        def blocked_query(*args):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("Detector was not released")
            return original_query(*args)

        with patch.object(cache, "persistent_bktree_query", side_effect=blocked_query):
            detector.start()
            assert entered.wait(5)
            timer = threading.Timer(0.1, release.set)
            timer.start()
            detector.stop()

        assert not cache.is_pending_scan_completed(90)
        retry = DuplicateDetector(paths, cache, MagicMock(), threshold=90,
                                  color_check=False)
        results = []
        retry.duplicates_found.connect(results.extend)
        retry.run()
        assert len(results) == 1
    finally:
        release.set()
        if timer is not None:
            timer.join()
        if detector is not None:
            detector.wait()
        cache.lmdb_close()


def test_detector_ai_phase_merges_pairs(tmp_path):
    """The AI phase upgrades an existing hash pair and adds new AI pairs."""
    file1, file2, file3 = _make_files(tmp_path,
                                      ["f1.png", "f2.png", "f3.png"])
    cache = _make_cache(tmp_path)
    try:
        detector = DuplicateDetector(
            [file1, file2, file3], cache, MagicMock(),
            threshold=90, ai_enabled=True, ai_threshold=90)
        detector.ai_available = True
        detector.exceptions_set = cache.get_all_exceptions_set()
        detector.scan_paths_set = set(detector.paths_to_scan)
        detector.path_to_hash = {}

        import struct
        st1 = os.stat(file1)
        st2 = os.stat(file2)
        id1 = f"{st1.st_dev}-{struct.pack('Q', st1.st_ino).hex()}"
        id2 = f"{st2.st_dev}-{struct.pack('Q', st2.st_ino).hex()}"
        merged = {
            frozenset((id1, id2)):
                DuplicateResult(file1, file2, "h", False, 92, 1,
                                DUPLICATE_METHOD_HASH, None)
        }
        # The AI phase reports that same pair again plus a new AI-only pair.
        fake_pairs = [(file1, file2, 90), (file2, file3, 93)]
        results_to_save_ai = []

        with patch("bagheeraview.core.faiss_worker.FaissPairSearcher") \
                as MockSearcher:
            mock_searcher = MockSearcher.return_value
            mock_searcher.run.return_value = fake_pairs
            detector._run_ai_phase(merged, results_to_save_ai)

        records = list(merged.values())
        assert len(records) == 2
        methods = sorted(r.method for r in records)
        assert DUPLICATE_METHOD_BOTH in methods
        assert DUPLICATE_METHOD_AI in methods
        assert len(results_to_save_ai) == 2
    finally:
        cache.lmdb_close()


def test_faiss_pair_search_generates_missing_and_stale_vectors(
        tmp_path, monkeypatch):
    from bagheeraview.core import faiss_worker

    paths = [tmp_path / f"{i}.png" for i in range(3)]
    for path in paths:
        Image.new("RGB", (4, 4), "red").save(path)
    outside = tmp_path / "outside.png"
    Image.new("RGB", (4, 4), "red").save(outside)
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    monkeypatch.setattr(faiss_worker, "_download_model_if_needed", lambda **_: None)
    vector = np.ones(1024, dtype=np.float32)
    conn = faiss_worker._open_embeddings_db()
    conn.executemany("INSERT INTO embeddings VALUES (?, ?, ?)", [
        (str(paths[0]), paths[0].stat().st_mtime, vector.tobytes()),
        (str(paths[1]), paths[1].stat().st_mtime, vector.tobytes()),
        (str(outside), outside.stat().st_mtime, vector.tobytes()),
    ])
    _mark_embeddings_current(conn, paths[:1])
    conn.commit()
    conn.close()
    embedded = []

    class Embedder:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def embed(self, image):
            embedded.append(image)
            return SimpleNamespace(
                embeddings=[SimpleNamespace(embedding=vector)])

    vision = SimpleNamespace(
        ImageEmbedderOptions=lambda **kwargs: kwargs,
        ImageEmbedder=SimpleNamespace(
            create_from_options=lambda _options: Embedder()))
    python = SimpleNamespace(
        BaseOptions=lambda **kwargs: kwargs, vision=vision)
    mp = SimpleNamespace(
        ImageFormat=SimpleNamespace(SRGB="srgb"),
        Image=lambda **kwargs: kwargs["data"], tasks=SimpleNamespace(python=python))
    monkeypatch.setitem(sys.modules, "mediapipe", mp)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks", mp.tasks)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks.python", python)

    vectors_progress = []
    search_progress = []
    searcher = faiss_worker.FaissPairSearcher(
        [str(p) for p in paths], 90,
        progress_callback=lambda current, total, msg:
            vectors_progress.append((current, total)),
        search_progress_callback=lambda current, total:
            search_progress.append((current, total)))
    assert len(searcher.run()) == 3
    assert len(embedded) == 2
    assert vectors_progress == [(1, 2), (2, 2)]
    assert search_progress == [(0, 3), (3, 3)]
    with sqlite3.connect(faiss_worker.DB_PATH) as conn:
        assert conn.execute(
            "SELECT stamp FROM embedding_file_states WHERE path = ?",
            (str(outside),)).fetchone() is None
        assert conn.execute(
            "SELECT embedding FROM embeddings WHERE path = ?",
            (str(outside),)).fetchone() == (vector.tobytes(),)

    vectors_progress.clear()
    search_progress.clear()
    assert len(searcher.run()) == 3
    assert len(embedded) == 2
    assert vectors_progress == []
    assert search_progress == [(0, 3), (3, 3)]
    original = paths[0].stat()
    Image.new("RGB", (4, 4), "blue").save(paths[0])
    os.utime(paths[0], ns=(original.st_atime_ns, original.st_mtime_ns))
    assert paths[0].stat().st_ctime_ns != original.st_ctime_ns
    assert len(searcher.run()) == 3
    assert len(embedded) == 3


def test_failed_embedding_regeneration_never_uses_legacy_vector(tmp_path, monkeypatch):
    from bagheeraview.core import faiss_worker

    path = tmp_path / "image.png"
    Image.new("RGB", (4, 4), "red").save(path)
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    monkeypatch.setattr(faiss_worker, "_download_model_if_needed", lambda **_: None)
    conn = faiss_worker._open_embeddings_db()
    conn.execute("INSERT INTO embeddings VALUES (?, ?, ?)",
                 (str(path), path.stat().st_mtime,
                  np.ones(1024, dtype=np.float32).tobytes()))
    conn.commit()
    conn.close()

    class Embedder:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def embed(self, _image):
            raise RuntimeError("model failure")

    vision = SimpleNamespace(
        ImageEmbedderOptions=lambda **kwargs: kwargs,
        ImageEmbedder=SimpleNamespace(create_from_options=lambda _options: Embedder()))
    python = SimpleNamespace(BaseOptions=lambda **kwargs: kwargs, vision=vision)
    mp = SimpleNamespace(ImageFormat=SimpleNamespace(SRGB="srgb"),
                         Image=lambda **kwargs: kwargs["data"],
                         tasks=SimpleNamespace(python=python))
    monkeypatch.setitem(sys.modules, "mediapipe", mp)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks", mp.tasks)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks.python", python)

    with pytest.raises(RuntimeError, match="model failure"):
        faiss_worker.FaissPairSearcher([str(path)], 90).run()
    worker = faiss_worker.FAISSSimilarSearchWorker(
        str(path), 90, "", "", visible_paths=[str(path)])
    errors, results = [], []
    worker.error.connect(errors.append)
    worker.results_found.connect(results.append)
    worker.run()
    assert len(errors) == 1 and "model failure" in errors[0]
    assert results == []
    with sqlite3.connect(faiss_worker.DB_PATH) as conn:
        assert conn.execute("SELECT COUNT(*) FROM embedding_file_states").fetchone() == (0,)


@pytest.mark.parametrize("consumer", ["duplicates", "similar"])
@pytest.mark.parametrize("change", ["file", "invalidation"])
def test_search_rejects_file_changed_after_indexing(
        tmp_path, monkeypatch, consumer, change):
    """It searches again, and gives up if the file does not stop changing."""
    from bagheeraview.core import duplicatecache, faiss_worker

    paths = _make_files(tmp_path, ["a.png", "b.png"])
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        faiss_worker.DB_PATH)
    conn = faiss_worker._open_embeddings_db()
    vector = np.ones(1024, dtype=np.float32).tobytes()
    conn.executemany("INSERT INTO embeddings VALUES (?, ?, ?)",
                     [(p, os.path.getmtime(p), vector) for p in paths])
    _mark_embeddings_current(conn, paths)
    conn.commit()
    conn.close()
    original_build = faiss_worker._build_faiss_index
    monkeypatch.setattr(faiss_worker, "_MAX_RETRIES", 2)
    searches = []

    def store_vector(conn, *_args):
        generation, = conn.execute(
            "SELECT COALESCE(MAX(generation), 0) FROM embedding_generations "
            "WHERE path = ?", (paths[0],)).fetchone()
        assert faiss_worker._store_embedding_batch(conn, [
            (paths[0], vector, generation,
             faiss_worker._embedding_file_stamp(paths[0]))])
        return {paths[0]}

    def refresh(conn, images, **_kwargs):
        assert images == paths
        return store_vector(conn)

    class Index:
        def __init__(self, vectors):
            self.index = original_build(vectors)

        def search(self, batch, k):
            searches.append(k)
            result = self.index.search(batch, k)
            if change == "file":
                original = os.stat(paths[0])
                with open(paths[0], "ab") as file:
                    file.write(b"changed")
                os.utime(paths[0], ns=(original.st_atime_ns, original.st_mtime_ns))
            else:
                assert duplicatecache._invalidate_embeddings([paths[0]])
                with faiss_worker._open_embeddings_db() as conn:
                    store_vector(conn)
            return result

    monkeypatch.setattr(faiss_worker, "_refresh_embeddings", refresh)
    monkeypatch.setattr(faiss_worker, "_build_faiss_index", Index)
    if consumer == "duplicates":
        searcher = faiss_worker.FaissPairSearcher(paths, 90)
        with pytest.raises(RuntimeError, match="changed during similarity analysis"):
            searcher.run()
        assert searcher.neighbor_snapshot is None
    else:
        worker = faiss_worker.FAISSSimilarSearchWorker(
            paths[0], 90, "", "", visible_paths=paths)
        results, errors = [], []
        worker.results_found.connect(results.append)
        worker.error.connect(errors.append)
        worker.run()
        assert results == []
        assert len(errors) == 1 and "changed during similarity analysis" in errors[0]
    assert len(searches) == 3


def test_invalidating_embedding_removes_its_file_stamp(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache, faiss_worker

    path = _make_files(tmp_path, ["a.png"])[0]
    db_path = str(tmp_path / "vectors.db")
    monkeypatch.setattr(faiss_worker, "DB_PATH", db_path)
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH", db_path)
    conn = faiss_worker._open_embeddings_db()
    conn.execute("INSERT INTO embeddings VALUES (?, ?, ?)",
                 (path, os.path.getmtime(path), b"vector"))
    _mark_embeddings_current(conn, [path])
    conn.commit()
    conn.close()
    assert duplicatecache._invalidate_embeddings([path])
    with sqlite3.connect(db_path) as conn:
        assert conn.execute("SELECT * FROM embeddings").fetchall() == []
        assert conn.execute("SELECT * FROM embedding_file_states").fetchall() == []
        assert conn.execute("SELECT generation FROM embedding_generations").fetchone() == (1,)


def test_faiss_pair_search_reports_multiple_batches(tmp_path, monkeypatch):
    from bagheeraview.core import faiss_worker

    paths = _make_files(tmp_path, [f"{i}.png" for i in range(130)])
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    conn = faiss_worker._open_embeddings_db()
    vector = np.ones(1024, dtype=np.float32).tobytes()
    conn.executemany("INSERT INTO embeddings VALUES (?, ?, ?)", [
        (path, os.path.getmtime(path), vector) for path in paths])
    _mark_embeddings_current(conn, paths)
    conn.commit()
    conn.close()

    class Index:
        def search(self, batch, k):
            return (np.zeros((len(batch), k)), np.full((len(batch), k), -1))

    monkeypatch.setattr(faiss_worker, "_build_faiss_index", lambda _vectors: Index())
    progress = []
    searcher = faiss_worker.FaissPairSearcher(
        paths, 90, search_progress_callback=lambda current, total:
            progress.append((current, total)))

    assert searcher.run() == []
    assert progress == [(0, 130), (128, 130), (130, 130)]


def test_faiss_incremental_search_compares_only_pairs_with_new_file(
        tmp_path, monkeypatch):
    from bagheeraview.core import faiss_worker

    paths = _make_files(tmp_path, ["a.png", "b.png", "new.png"])
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    vectors = np.zeros((3, 1024), dtype=np.float32)
    vectors[0, :2] = (1, 0)
    vectors[1, :2] = (0.9, 0.43589)
    vectors[2, :2] = (0.99, 0.14107)
    conn = faiss_worker._open_embeddings_db()
    conn.executemany("INSERT INTO embeddings VALUES (?, ?, ?)", [
        (path, os.path.getmtime(path), vector.tobytes())
        for path, vector in zip(paths, vectors)])
    _mark_embeddings_current(conn, paths)
    conn.commit()
    conn.close()
    original_build = faiss_worker._build_faiss_index
    searches = []

    class Index:
        def __init__(self, vectors):
            self.size = len(vectors)
            self.index = original_build(vectors)

        def search(self, batch, k):
            searches.append((len(batch), self.size))
            return self.index.search(batch, k)

    monkeypatch.setattr(faiss_worker, "_build_faiss_index", Index)
    baseline = faiss_worker.FaissPairSearcher(paths[:2], 85, top_k=1)
    baseline.run()
    searches.clear()
    searcher = faiss_worker.FaissPairSearcher(
        paths, 85, top_k=1, neighbor_snapshot=baseline.neighbor_snapshot)
    pairs = {frozenset((p1, p2)) for p1, p2, _ in searcher.run()}
    expected = faiss_worker.FaissPairSearcher(paths, 85, top_k=1).run()
    assert pairs == {frozenset((p1, p2)) for p1, p2, _ in expected}
    assert searches[:2] == [(1, 3), (2, 1)]


def test_incremental_neighbors_rebuild_for_regenerated_unlisted_image(
        tmp_path, monkeypatch):
    from bagheeraview.core import faiss_worker

    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png"])
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    vectors = np.zeros((3, 1024), dtype=np.float32)
    vectors[0, :2] = (1, 0)
    vectors[1, :2] = (0, 1)
    vectors[2, :2] = (0.8, 0.6)
    conn = faiss_worker._open_embeddings_db()
    conn.executemany("INSERT INTO embeddings VALUES (?, ?, ?)", [
        (path, os.path.getmtime(path), vector.tobytes())
        for path, vector in zip(paths, vectors)])
    _mark_embeddings_current(conn, paths)
    conn.commit()
    conn.close()
    baseline = faiss_worker.FaissPairSearcher(paths, 1, top_k=1)
    baseline.run()
    original_refresh = faiss_worker._refresh_embeddings

    def regenerate(conn, _paths, **_kwargs):
        with open(paths[0], "wb") as file:
            file.write(b"changed")
        conn.execute("UPDATE embeddings SET embedding = ? WHERE path = ?",
                     (vectors[1].tobytes(), paths[0]))
        conn.execute("DELETE FROM embedding_file_states WHERE path = ?", (paths[0],))
        _mark_embeddings_current(conn, paths[:1])
        conn.commit()
        return {paths[0]}

    monkeypatch.setattr(faiss_worker, "_refresh_embeddings", regenerate)
    incremental = faiss_worker.FaissPairSearcher(
        paths, 1, top_k=1, neighbor_snapshot=baseline.neighbor_snapshot)
    actual = incremental.run()
    monkeypatch.setattr(faiss_worker, "_refresh_embeddings", original_refresh)
    expected = faiss_worker.FaissPairSearcher(paths, 1, top_k=1).run()
    normalize = lambda pairs: {frozenset((a, b)): score for a, b, score in pairs}
    assert normalize(actual) == normalize(expected)


@pytest.mark.parametrize("removed", [0, 4])
def test_faiss_incremental_matches_full_topk_after_scope_change(
        tmp_path, monkeypatch, removed):
    from bagheeraview.core import faiss_worker

    paths = _make_files(tmp_path, [f"{i:02}.png" for i in range(23)])
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    rng = np.random.default_rng(128)
    vectors = np.zeros((len(paths), 1024), dtype=np.float32)
    vectors[:, :8] = rng.normal(size=(len(paths), 8))
    conn = faiss_worker._open_embeddings_db()
    conn.executemany("INSERT INTO embeddings VALUES (?, ?, ?)", [
        (path, os.path.getmtime(path), vector.tobytes())
        for path, vector in zip(paths, vectors)])
    _mark_embeddings_current(conn, paths)
    conn.commit()
    conn.close()
    baseline_paths = paths[:22]
    baseline = faiss_worker.FaissPairSearcher(baseline_paths, 0)
    baseline.run()
    current = baseline_paths[removed:] + paths[22:]
    incremental = faiss_worker.FaissPairSearcher(
        current, 0, neighbor_snapshot=baseline.neighbor_snapshot)
    actual = incremental.run()
    expected = faiss_worker.FaissPairSearcher(current, 0).run()
    normalize = lambda pairs: {frozenset((p1, p2)): score
                               for p1, p2, score in pairs}
    assert normalize(actual) == normalize(expected)


def test_faiss_incremental_respects_global_topk_when_adding_and_removing(
        tmp_path, monkeypatch):
    from bagheeraview.core import faiss_worker

    paths = _make_files(tmp_path, [f"{i:02}.png" for i in range(13)])
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    angles = [0.0, 0.3] + list(np.linspace(0.1, 0.2, 10)) + [1.0]
    vectors = np.zeros((len(paths), 1024), dtype=np.float32)
    vectors[:, 0] = np.cos(angles)
    vectors[:, 1] = np.sin(angles)
    conn = faiss_worker._open_embeddings_db()
    conn.executemany("INSERT INTO embeddings VALUES (?, ?, ?)", [
        (path, os.path.getmtime(path), vector.tobytes())
        for path, vector in zip(paths, vectors)])
    _mark_embeddings_current(conn, paths)
    conn.commit()
    conn.close()
    baseline = faiss_worker.FaissPairSearcher(paths[:12], 1)
    before = baseline.run()
    old_pair = frozenset(paths[:2])
    assert old_pair not in {frozenset((a, b)) for a, b, _ in before}

    for current in (paths, paths[:2] + paths[6:]):
        incremental = faiss_worker.FaissPairSearcher(
            current, 1, neighbor_snapshot=baseline.neighbor_snapshot)
        actual = {frozenset((a, b)) for a, b, _ in incremental.run()}
        full = {frozenset((a, b)) for a, b, _ in
                faiss_worker.FaissPairSearcher(current, 1).run()}
        assert actual == full
        if len(current) == 9:
            assert old_pair in actual
        else:
            assert sum(paths[-1] in pair for pair in actual) == 10


def test_detector_persists_ai_neighbors_for_incremental_search(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache, faiss_worker

    paths = _make_files(tmp_path, [f"{i:02}.png" for i in range(13)])
    db_path = str(tmp_path / "vectors.db")
    monkeypatch.setattr(faiss_worker, "DB_PATH", db_path)
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH", db_path)
    rng = np.random.default_rng(42)
    vectors = np.zeros((len(paths), 1024), dtype=np.float32)
    vectors[:, :8] = rng.normal(size=(len(paths), 8))
    conn = faiss_worker._open_embeddings_db()
    conn.executemany("INSERT INTO embeddings VALUES (?, ?, ?)", [
        (path, os.path.getmtime(path), vector.tobytes())
        for path, vector in zip(paths, vectors)])
    _mark_embeddings_current(conn, paths)
    conn.commit()
    conn.close()
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        first = DuplicateDetector(paths[:12], cache, MagicMock(), ai_enabled=True,
                                  color_check=False)
        first.ai_available = True
        first.run()
        assert cache.get_ai_neighbors() is not None

        calls = []
        original_build = faiss_worker._build_faiss_index

        class Index:
            def __init__(self, vectors):
                self.size = len(vectors)
                self.index = original_build(vectors)

            def search(self, batch, k):
                calls.append((len(batch), self.size))
                return self.index.search(batch, k)

        monkeypatch.setattr(faiss_worker, "_build_faiss_index", Index)
        second = DuplicateDetector(paths, cache, MagicMock(), ai_enabled=True,
                                   color_check=False)
        second.ai_available = True
        second.run()
        assert calls == [(1, 13), (12, 1)]
        forced = DuplicateDetector(paths[:1], cache, MagicMock(), ai_enabled=True,
                                   force_full=True, color_check=False)
        forced.ai_available = True
        forced.run()
        calls.clear()
        repeat = DuplicateDetector(paths, cache, MagicMock(), ai_enabled=True,
                                   color_check=False)
        repeat.ai_available = True
        with patch.object(cache, "get_ai_neighbors",
                          wraps=cache.get_ai_neighbors) as neighbors:
            repeat.run()
        neighbors.assert_not_called()
        assert calls == []
    finally:
        cache.lmdb_close()


def test_ai_search_of_a_library_smaller_than_the_record_is_incremental(
        tmp_path, monkeypatch):
    """Images analyzed outside the library do not repeat its AI search."""
    from bagheeraview.core import duplicatecache, faiss_worker

    outside = _make_files(tmp_path, [f"outside{i}.png" for i in range(3)])
    library = _make_files(tmp_path, [f"library{i:02}.png" for i in range(14)])
    paths = outside + library
    db_path = str(tmp_path / "vectors.db")
    monkeypatch.setattr(faiss_worker, "DB_PATH", db_path)
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH", db_path)
    rng = np.random.default_rng(7)
    vectors = np.zeros((len(paths), 1024), dtype=np.float32)
    vectors[:, :8] = rng.normal(size=(len(paths), 8))
    conn = faiss_worker._open_embeddings_db()
    conn.executemany("INSERT INTO embeddings VALUES (?, ?, ?)", [
        (path, os.path.getmtime(path), vector.tobytes())
        for path, vector in zip(paths, vectors)])
    _mark_embeddings_current(conn, paths)
    conn.commit()
    conn.close()
    cache = _make_cache(tmp_path)
    queried = []
    original_build = faiss_worker._build_faiss_index

    class Index:
        def __init__(self, vectors):
            self.size = len(vectors)
            self.index = original_build(vectors)

        def search(self, batch, k):
            queried.append((len(batch), self.size))
            return self.index.search(batch, k)

    monkeypatch.setattr(faiss_worker, "_build_faiss_index", Index)

    def scan(selected, **kwargs):
        queried.clear()
        detector = DuplicateDetector(selected, cache, MagicMock(), ai_enabled=True,
                                     color_check=False, **kwargs)
        detector.ai_available = True
        detector.run()
        return list(queried)

    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        scan(outside)
        scan(library[:12])
        assert scan(library[:13]) == [(1, 13), (12, 1)]
        # A small scan does not replace the neighbors of the library.
        scan(outside[:1] + library[:2] + library[13:])
        assert len(cache.get_ai_neighbors()["neighbors"]) == 13
        assert scan(library) == [(1, 14), (13, 1)]
        # Another threshold needs the same neighbors.
        assert scan(library, ai_threshold=10) == []
        assert scan(library, force_full=True) == [(14, 14)]
    finally:
        cache.lmdb_close()


@pytest.mark.parametrize("ai_enabled", [False, True])
@pytest.mark.parametrize("cached_hashes", [False, True])
def test_detector_progress_reserves_ai_phase(
        tmp_path, monkeypatch, ai_enabled, cached_hashes):
    from bagheeraview.core import faiss_worker

    paths = _make_files(tmp_path, [f"{i}.png" for i in range(10)])
    if not cached_hashes:
        for path in paths:
            Image.new("RGB", (4, 4), "red").save(path)
    cache = MagicMock()
    cache.get_all_exceptions_set.return_value = set()
    cache.get_hash_infos_for_files.side_effect = lambda items: [
        ("0" * 16, None, paths[index]) if cached_hashes else (None, 0, None)
        for index in range(len(items))]
    cache.get_all_pending_duplicates.return_value = []
    cache.get_completed_scan_snapshot.return_value = (None, None, None)
    cache.is_pending_scan_completed.return_value = False
    cache.persistent_bktree_query.return_value = []
    cache.add_hashes_batch.side_effect = lambda entries, progress_callback: [
        progress_callback(index, len(entries), entry[0])
        for index, entry in enumerate(entries, 1)]

    class Pool:
        def maxThreadCount(self):
            return 2

        def start(self, worker):
            worker.run()

    class Searcher:
        def __init__(self, *_args, progress_callback,
                     search_progress_callback, **_kwargs):
            self.vectors = progress_callback
            self.search = search_progress_callback
            self.neighbor_snapshot = None

        def run(self):
            self.vectors(1, 2, "ignored")
            self.vectors(2, 2, "ignored")
            self.search(0, 4)
            self.search(2, 4)
            self.search(4, 4)
            return []

    monkeypatch.setattr(faiss_worker, "FaissPairSearcher", Searcher)
    detector = DuplicateDetector(
        paths, cache, SimpleNamespace(get_pool=Pool), ai_enabled=ai_enabled)
    detector.ai_available = True
    updates = []
    detector.progress_update.connect(lambda *args: updates.append(args))
    detector.run()

    values = [current for current, _total, _message in updates]
    assert values == sorted(values)
    assert all(total == len(paths) * (3 if ai_enabled else 2)
               for _current, total, _message in updates)
    if ai_enabled:
        assert [22, 25, 25, 27, 30] == values[-8:-3]
    assert values[-1] == (30 if ai_enabled else 20)


def test_pending_passes_thresholds(tmp_path):
    """AI-only records are rejected when the AI pipeline is disabled."""
    file1, file2 = _make_files(tmp_path, ["f1.png", "f2.png"])
    cache = _make_cache(tmp_path)
    try:
        detector = DuplicateDetector([file1, file2], cache, MagicMock(),
                                     threshold=90, ai_enabled=False)
        ai_res = DuplicateResult(file1, file2, None, False, None, 1,
                                 DUPLICATE_METHOD_AI, 93)
        assert detector._pending_passes_thresholds(ai_res) is False

        detector_ai = DuplicateDetector([file1, file2], cache, MagicMock(),
                                        threshold=90, ai_enabled=True,
                                        ai_threshold=90)
        assert detector_ai._pending_passes_thresholds(ai_res) is True

        hash_res = DuplicateResult(file1, file2, None, False, 91, 1,
                                   DUPLICATE_METHOD_HASH, None)
        assert detector._pending_passes_thresholds(hash_res) is True
    finally:
        cache.lmdb_close()


def test_detector_early_exit_ignores_unavailable_paths(tmp_path):
    """Paths deleted after the view was loaded must not force a rescan."""
    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png"])
    missing = str(tmp_path / "gone.png")
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        DuplicateDetector(paths + [missing], cache, MagicMock(),
                          color_check=False).run()
        repeat = DuplicateDetector(paths + [missing], cache, MagicMock(),
                                   color_check=False)
        # Only the full analysis path revalidates legacy pending pairs.
        with patch.object(cache, "remove_legacy_pending_for_scope",
                          wraps=cache.remove_legacy_pending_for_scope) as full:
            repeat.run()
        full.assert_not_called()

        # A path that becomes available later is analyzed as a new file.
        open(missing, "wb").write(b"dummy")
        cache.add_hash_for_path(missing, "0" * 16, os.path.getmtime(missing))
        appeared = DuplicateDetector(paths + [missing], cache, MagicMock(),
                                     color_check=False)
        with patch.object(cache, "persistent_bktree_query",
                          wraps=cache.persistent_bktree_query) as query:
            appeared.run()
        assert [call.args[0] for call in query.call_args_list] == ["0" * 16]
    finally:
        cache.lmdb_close()


def test_ai_neighbors_binary_round_trip(tmp_path):
    from bagheeraview.core.duplicatecache import (
        _decode_ai_neighbors, _encode_ai_neighbors)

    snapshot = {"top_k": 2, "neighbors": {
        "/a": [["/a", 1.0000005960464478], ["/b", 0.5]],
        "/b": [["/b", 1.0], ["/\udcffraw", 0.25]],
        "/empty": [],
    }}
    assert _decode_ai_neighbors(_encode_ai_neighbors(snapshot)) == snapshot
    vectors = {path: bytes([index]) * 8
               for index, path in enumerate(snapshot["neighbors"])}
    with_vectors = {**snapshot, "vectors": vectors}
    assert _decode_ai_neighbors(_encode_ai_neighbors(with_vectors)) == with_vectors
    with pytest.raises(ValueError):
        _decode_ai_neighbors(_encode_ai_neighbors(with_vectors)[:-3])
    with pytest.raises(ValueError):
        _decode_ai_neighbors(_encode_ai_neighbors(snapshot)[:-3])

    cache = _make_cache(tmp_path)
    try:
        cache.set_pending_scan_metadata(90, ai_neighbors=snapshot)
        assert cache.get_ai_neighbors() == snapshot
    finally:
        cache.lmdb_close()


def test_realpath_map_matches_os_realpath(tmp_path):
    from bagheeraview.core.duplicatecache import _realpath_map

    real_dir = tmp_path / "real"
    real_dir.mkdir()
    (real_dir / "a.png").write_bytes(b"x")
    (tmp_path / "linkdir").symlink_to(real_dir)
    (real_dir / "link.png").symlink_to(real_dir / "a.png")
    paths = [str(real_dir / "a.png"), str(tmp_path / "linkdir" / "a.png"),
             str(real_dir / "link.png"), str(real_dir / "missing.png")]
    assert _realpath_map(paths) == {p: os.path.realpath(p) for p in paths}


def test_faiss_searcher_ignores_repeated_paths(tmp_path):
    from bagheeraview.core.faiss_worker import FaissPairSearcher

    paths = _make_files(tmp_path, ["a.png", "b.png"])
    searcher = FaissPairSearcher(paths + [paths[0]], 80)
    assert searcher.paths == paths


class _InlinePool:
    def maxThreadCount(self):
        return 2

    def start(self, worker):
        worker.run()


def test_hash_worker_start_failure_fails_scan_without_caching_image_failure(
        tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    path = tmp_path / "photo.png"
    Image.new("RGB", (16, 16)).save(path)
    cache = _make_cache(tmp_path)
    detector = DuplicateDetector(
        [str(path)], cache, SimpleNamespace(get_pool=_InlinePool),
        color_check=False)
    failures = []
    detector.detection_failed.connect(failures.append)

    original_call = duplicatecache.call_abandonable

    def fail_hash(*args, **kwargs):
        if kwargs.get("name") == "DuplicateHash":
            raise RuntimeError("thread unavailable")
        return original_call(*args, **kwargs)

    monkeypatch.setattr(duplicatecache, "call_abandonable", fail_hash)
    try:
        detector.run()
        assert failures and "thread unavailable" in failures[0]
        assert cache.get_hash_failures() == {}
    finally:
        cache.lmdb_close()


def test_stopping_detector_during_blocked_histogram_preserves_cache_lifetime(
        tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    paths = [tmp_path / f"{number}.png" for number in range(2)]
    for path in paths:
        Image.new("RGB", (16, 16), "red").save(path)
    entered, release, completed = (threading.Event() for _ in range(3))

    def blocked_signature(_path):
        entered.set()
        release.wait(5)
        completed.set()
        return duplicatecache.ImageSignature(
            np.ones(8), np.zeros((64, 64), np.uint8), None)

    monkeypatch.setattr(duplicatecache, "compute_image_signature", blocked_signature)
    cache = _make_cache(tmp_path)
    pool = QThreadPool()
    pool.setMaxThreadCount(2)
    detector = DuplicateDetector(
        [str(path) for path in paths], cache,
        SimpleNamespace(get_pool=lambda: pool), color_check=True)
    results = []
    detector.duplicates_found.connect(results.append)
    closed = False
    detector.start()
    try:
        assert entered.wait(5)
        start = time.monotonic()
        detector.stop()
        assert time.monotonic() - start < 2
        assert pool.waitForDone(2000)
        cache.lmdb_close()
        closed = True
        release.set()
        assert completed.wait(5)
        get_qapp().processEvents()
        assert results == []
    finally:
        release.set()
        if detector.isRunning():
            detector.stop()
        assert pool.waitForDone(5000)
        if not closed:
            cache.lmdb_close()


def test_stopping_detector_during_blocked_hash_does_not_finish_scan(
        tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache

    path = tmp_path / "photo.png"
    Image.new("RGB", (16, 16)).save(path)
    entered, release, completed = (threading.Event() for _ in range(3))
    original_open = Image.open

    def blocked_open(*args, **kwargs):
        if threading.current_thread().name == "DuplicateHash":
            entered.set()
            release.wait(5)
        return original_open(*args, **kwargs)

    original_hash = duplicatecache.imagehash.dhash

    def tracked_hash(image):
        try:
            return original_hash(image)
        finally:
            completed.set()

    monkeypatch.setattr(duplicatecache.PIL.Image, "open", blocked_open)
    monkeypatch.setattr(duplicatecache.imagehash, "dhash", tracked_hash)
    cache = _make_cache(tmp_path)
    pending = MagicMock(side_effect=AssertionError("Cancelled scan loaded pending pairs"))
    monkeypatch.setattr(cache, "get_all_pending_duplicates", pending)
    pool = QThreadPool()
    pool.setMaxThreadCount(1)
    detector = DuplicateDetector(
        [str(path)], cache, SimpleNamespace(get_pool=lambda: pool),
        color_check=False)
    results = []
    detector.duplicates_found.connect(results.append)
    closed = False
    detector.start()
    try:
        assert entered.wait(5)
        start = time.monotonic()
        detector.stop()
        assert time.monotonic() - start < 2
        assert pool.waitForDone(2000)
        assert cache.get_hash_failures() == {}
        assert cache.get_hashed_paths() == []
        cache.lmdb_close()
        closed = True
        release.set()
        assert completed.wait(5)
        get_qapp().processEvents()
        pending.assert_not_called()
        assert results == []
    finally:
        release.set()
        if detector.isRunning():
            detector.stop()
        assert pool.waitForDone(5000)
        if not closed:
            cache.lmdb_close()


def test_stopping_retained_path_check_does_not_hold_cache(tmp_path, monkeypatch):
    path = str(tmp_path / "retained.png")
    digest = hashlib.sha256(os.fsencode(path)).digest()
    entered, release, completed = (threading.Event() for _ in range(3))
    original_exists = os.path.exists

    def blocked_exists(candidate):
        if threading.current_thread().name == "DuplicateRetainedPaths":
            entered.set()
            release.wait(5)
            try:
                return original_exists(candidate)
            finally:
                completed.set()
        return original_exists(candidate)

    cache = _make_cache(tmp_path)
    monkeypatch.setattr(cache, "get_hashed_paths", lambda: [path])
    monkeypatch.setattr(os.path, "exists", blocked_exists)
    detector = DuplicateDetector([], cache, SimpleNamespace())
    results = []
    caller = threading.Thread(
        target=lambda: results.append(detector._record_has_existing_files({digest})))
    closed = False
    caller.start()
    try:
        assert entered.wait(5)
        detector._is_running = False
        caller.join(2)
        assert not caller.is_alive()
        assert results == [None]
        cache.lmdb_close()
        closed = True
        release.set()
        assert completed.wait(5)
    finally:
        detector._is_running = False
        release.set()
        caller.join(5)
        if not closed:
            cache.lmdb_close()


@pytest.mark.parametrize("stage", ["realpath", "stat"])
def test_stopping_detector_during_blocked_path_checks(
        tmp_path, monkeypatch, stage):
    from bagheeraview.core import duplicatecache

    path = tmp_path / "photo.png"
    Image.new("RGB", (16, 16)).save(path)
    entered, release, completed = (threading.Event() for _ in range(3))
    operation = "lstat" if stage == "realpath" else "stat"
    worker_name = "DuplicateRealpaths" if stage == "realpath" else "DuplicateFileStats"
    original = getattr(os, operation)

    def blocked(name, *args, **kwargs):
        if (threading.current_thread().name == worker_name
                and isinstance(name, (str, os.PathLike))
                and os.fspath(name) == str(path)):
            entered.set()
            release.wait(5)
            completed.set()
        return original(name, *args, **kwargs)

    monkeypatch.setattr(duplicatecache.os, operation, blocked)
    cache = _make_cache(tmp_path)
    pool = QThreadPool()
    detector = DuplicateDetector(
        [str(path)], cache, SimpleNamespace(get_pool=lambda: pool),
        color_check=False)
    closed = False
    detector.start()
    try:
        assert entered.wait(5)
        start = time.monotonic()
        detector.stop()
        assert time.monotonic() - start < 2
        assert pool.waitForDone(2000)
        cache.lmdb_close()
        closed = True
        release.set()
        assert completed.wait(5)
    finally:
        release.set()
        if detector.isRunning():
            detector.stop()
        assert pool.waitForDone(5000)
        if not closed:
            cache.lmdb_close()


def _scan_query_count(cache, selected, **kwargs):
    worker = DuplicateDetector(selected, cache,
                               SimpleNamespace(get_pool=_InlinePool),
                               threshold=90, color_check=False, **kwargs)
    with patch.object(cache, "persistent_bktree_query",
                      wraps=cache.persistent_bktree_query) as query, \
            patch("bagheeraview.core.duplicatecache.HashWorker.run",
                  autospec=True, side_effect=_count_hash) as hashed:
        worker.run()
    return query.call_count, hashed.call_count


_ORIGINAL_HASH_RUN = None


def _count_hash(worker):
    return _ORIGINAL_HASH_RUN(worker)


@pytest.fixture
def _hash_counter():
    global _ORIGINAL_HASH_RUN
    from bagheeraview.core.duplicatecache import HashWorker
    _ORIGINAL_HASH_RUN = HashWorker.run
    yield


def test_repeated_smaller_scan_does_not_reprocess_changed_file(
        tmp_path, monkeypatch, _hash_counter):
    """A file changed after a larger scan is processed once per scope."""
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = [str(tmp_path / f"{index}.png") for index in range(4)]
    for path in paths:
        Image.new("RGB", (9, 8), "red").save(path)
    cache = _make_cache(tmp_path)
    try:
        assert _scan_query_count(cache, paths) == (4, 4)
        Image.new("RGB", (9, 8), "blue").save(paths[0])
        os.utime(paths[0], (1, 1))
        assert _scan_query_count(cache, paths[:2]) == (1, 1)
        # Repeating the same smaller scan must not hash or query it again.
        assert _scan_query_count(cache, paths[:2]) == (0, 0)
        # A new file added in the smaller scope is also processed once, and
        # the partially checked file is not queried again because of it.
        extra = str(tmp_path / "extra.png")
        Image.new("RGB", (9, 8), "green").save(extra)
        assert _scan_query_count(cache, paths[:2] + [extra]) == (1, 1)
        assert _scan_query_count(cache, paths[:2] + [extra]) == (0, 0)
        # The larger scan still rechecks the changed file against all files.
        assert _scan_query_count(cache, paths) == (1, 0)
        assert _scan_query_count(cache, paths) == (0, 0)
    finally:
        cache.lmdb_close()


def test_added_files_do_not_reanalyze_partially_checked_ones(
        tmp_path, monkeypatch, _hash_counter):
    """With files analyzed outside the library, its scans stay partial."""
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))

    def image(name):
        path = str(tmp_path / name)
        Image.new("RGB", (9, 8), "red").save(path)
        return path

    outside = [image(f"outside{index}.png") for index in range(2)]
    library = [image(f"library{index}.png") for index in range(5)]
    cache = _make_cache(tmp_path)
    try:
        assert _scan_query_count(cache, outside) == (2, 2)
        assert _scan_query_count(cache, library) == (5, 5)
        for index in range(3):
            library.append(image(f"added{index}.png"))
            assert _scan_query_count(cache, library) == (1, 1)
        # Removing files or scanning a part does not need it either.
        assert _scan_query_count(cache, library[1:]) == (0, 0)
        assert _scan_query_count(cache, library[:3]) == (0, 0)
        assert len(cache.get_all_pending_duplicates(set(library))) == 28
        # The pairs with the files outside the library are still missing.
        everything = outside + library
        assert _scan_query_count(cache, everything)[0] == 8
        assert len(cache.get_all_pending_duplicates(set(everything))) == 45
        assert _scan_query_count(cache, everything) == (0, 0)
    finally:
        cache.lmdb_close()


def test_file_changed_in_another_scan_is_compared_again(
        tmp_path, monkeypatch, _hash_counter):
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = [str(tmp_path / f"{index}.png") for index in range(4)]
    for path in paths:
        Image.new("RGB", (9, 8), "red").save(path)
    cache = _make_cache(tmp_path)
    try:
        _scan_query_count(cache, paths[:1])
        _scan_query_count(cache, paths[1:])
        os.utime(paths[1], (1, 1))
        assert _scan_query_count(cache, paths[1:3]) == (1, 1)
        assert len(cache.get_all_pending_duplicates(set(paths[1:]))) == 2
        # paths[3] was compared with the previous content of paths[1].
        assert _scan_query_count(cache, paths[1:]) == (1, 0)
        assert len(cache.get_all_pending_duplicates(set(paths[1:]))) == 3
    finally:
        cache.lmdb_close()


def test_partial_paths_storage():
    from bagheeraview.core import duplicatecache as dc

    digests = [bytes([index]) * 32 for index in range(20)]
    stored = b"".join(digests)
    partial = {digests[0]: frozenset(digests[:9]), digests[1]: frozenset(digests)}
    values = dc._encode_partial_paths(partial, stored)
    assert dc._decode_partial_paths(*values, stored) == partial
    # Paths changed by an earlier version, and records written by it.
    unknown = dict.fromkeys(partial, frozenset())
    assert dc._decode_partial_paths(*values, stored[32:]) == unknown
    assert dc._decode_partial_paths(values[0], None, stored) == unknown
    # Only the most used sets are kept.
    many = {digest: frozenset(digests[:index + 1])
            for index, digest in enumerate(digests)}
    decoded = dc._decode_partial_paths(
        *dc._encode_partial_paths(many, stored), stored)
    assert sum(map(bool, decoded.values())) == dc._MAX_COVERAGES


def test_unreadable_image_is_not_hashed_again_until_it_changes(
        tmp_path, monkeypatch, _hash_counter):
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = [str(tmp_path / f"{index}.png") for index in range(2)]
    for path in paths:
        Image.new("RGB", (9, 8), "red").save(path)
    broken = str(tmp_path / "broken.png")
    with open(broken, "wb") as file:
        file.write(b"not an image")
    cache = _make_cache(tmp_path)
    try:
        assert _scan_query_count(cache, paths + [broken]) == (2, 3)
        assert _scan_query_count(cache, paths + [broken]) == (0, 0)
        # A forced full scan retries it.
        assert _scan_query_count(cache, paths + [broken], force_full=True)[1] == 1
        # Fixing the file makes it a normal image again.
        Image.new("RGB", (9, 8), "red").save(broken)
        os.utime(broken, (5, 5))
        assert _scan_query_count(cache, paths + [broken]) == (1, 1)
        assert cache.get_hash_failures() == {}
    finally:
        cache.lmdb_close()


def test_unreadable_image_embedding_failure_is_remembered(tmp_path, monkeypatch):
    from bagheeraview.core import faiss_worker

    good = tmp_path / "good.png"
    Image.new("RGB", (4, 4), "red").save(good)
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not an image")
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    monkeypatch.setattr(faiss_worker, "_download_model_if_needed", lambda **_: None)
    embedded = []
    vector = np.ones(1024, dtype=np.float32)

    class Embedder:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def embed(self, image):
            embedded.append(image)
            return SimpleNamespace(embeddings=[SimpleNamespace(embedding=vector)])

    vision = SimpleNamespace(
        ImageEmbedderOptions=lambda **kwargs: kwargs,
        ImageEmbedder=SimpleNamespace(create_from_options=lambda _o: Embedder()))
    python = SimpleNamespace(BaseOptions=lambda **kwargs: kwargs, vision=vision)
    mp = SimpleNamespace(ImageFormat=SimpleNamespace(SRGB="srgb"),
                         Image=lambda **kwargs: kwargs["data"],
                         tasks=SimpleNamespace(python=python))
    monkeypatch.setitem(sys.modules, "mediapipe", mp)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks", mp.tasks)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks.python", python)

    progress = []
    conn = faiss_worker._open_embeddings_db()
    try:
        faiss_worker._refresh_embeddings(
            conn, [str(good), str(broken)],
            progress_callback=lambda cur, total, _msg: progress.append(total))
        assert len(embedded) == 1
        rows = dict(conn.execute("SELECT path, embedding FROM embeddings"))
        assert rows[str(broken)] is None
        progress.clear()
        faiss_worker._refresh_embeddings(
            conn, [str(good), str(broken)],
            progress_callback=lambda cur, total, _msg: progress.append(total))
        assert progress == [] and len(embedded) == 1
        # Once the file changes it is processed again.
        Image.new("RGB", (4, 4), "blue").save(broken)
        os.utime(broken, (7, 7))
        faiss_worker._refresh_embeddings(conn, [str(good), str(broken)])
        assert len(embedded) == 2
    finally:
        conn.close()


@pytest.mark.parametrize("change", ["invalidation", "preserved_mtime"])
def test_inflight_embedding_cannot_replace_newer_state(tmp_path, monkeypatch, change):
    from bagheeraview.core import duplicatecache, faiss_worker

    path = tmp_path / "image.png"
    Image.new("RGB", (16, 16), "red").save(path)
    db_path = str(tmp_path / "vectors.db")
    monkeypatch.setattr(faiss_worker, "DB_PATH", db_path)
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH", db_path)
    monkeypatch.setattr(faiss_worker, "_download_model_if_needed", lambda **_: None)
    conn = faiss_worker._open_embeddings_db()
    conn.close()
    entered, release = threading.Event(), threading.Event()
    old_vector = np.ones(1024, dtype=np.float32)
    new_vector = np.full(1024, 2, dtype=np.float32)

    class Embedder:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def embed(self, _image):
            if threading.current_thread().name == "SlowEmbedding":
                entered.set()
                if not release.wait(5):
                    raise TimeoutError("embedding was not released")
                vector = old_vector
            else:
                vector = new_vector
            return SimpleNamespace(embeddings=[SimpleNamespace(embedding=vector)])

    vision = SimpleNamespace(
        ImageEmbedderOptions=lambda **kwargs: kwargs,
        ImageEmbedder=SimpleNamespace(create_from_options=lambda _o: Embedder()))
    python = SimpleNamespace(BaseOptions=lambda **kwargs: kwargs, vision=vision)
    mp = SimpleNamespace(ImageFormat=SimpleNamespace(SRGB="srgb"),
                         Image=lambda **kwargs: kwargs["data"],
                         tasks=SimpleNamespace(python=python))
    monkeypatch.setitem(sys.modules, "mediapipe", mp)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks", mp.tasks)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks.python", python)
    errors = []

    def generate_old():
        conn = faiss_worker._open_embeddings_db()
        try:
            faiss_worker._refresh_embeddings(conn, [str(path)])
        except Exception as exc:
            errors.append(exc)
        finally:
            conn.close()

    thread = threading.Thread(target=generate_old, name="SlowEmbedding")
    thread.start()
    try:
        assert entered.wait(5)
        if change == "invalidation":
            assert duplicatecache._invalidate_embeddings([str(path)])
            conn = faiss_worker._open_embeddings_db()
            try:
                faiss_worker._refresh_embeddings(conn, [str(path)])
            finally:
                conn.close()
        else:
            original = path.stat()
            Image.new("RGB", (16, 16), "blue").save(path)
            os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
            assert path.stat().st_ctime_ns != original.st_ctime_ns
        release.set()
        thread.join(5)
        assert not thread.is_alive()
        assert len(errors) == 1 and "changed during similarity analysis" in str(errors[0])
        with sqlite3.connect(db_path) as conn:
            row = conn.execute("SELECT embedding FROM embeddings WHERE path = ?",
                               (str(path),)).fetchone()
        assert row == ((new_vector.tobytes(),) if change == "invalidation" else None)
    finally:
        release.set()
        thread.join(5)


def test_embedding_batch_rolls_back_if_one_generation_changed(tmp_path, monkeypatch):
    from bagheeraview.core import duplicatecache, faiss_worker

    db_path = str(tmp_path / "vectors.db")
    monkeypatch.setattr(faiss_worker, "DB_PATH", db_path)
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH", db_path)
    paths = _make_files(tmp_path, ["a.png", "b.png"])
    conn = faiss_worker._open_embeddings_db()
    try:
        entries = [(p, b"vector", 0,
                    faiss_worker._embedding_file_stamp(p)) for p in paths]
        assert duplicatecache._invalidate_embeddings([paths[1]])
        with pytest.raises(RuntimeError, match="changed during similarity analysis"):
            faiss_worker._store_embedding_batch(conn, entries)
        assert conn.execute("SELECT path FROM embeddings").fetchall() == []
        assert conn.execute("SELECT path FROM embedding_file_states").fetchall() == []
    finally:
        conn.close()


def test_embedding_batch_rolls_back_if_cancelled_during_write(tmp_path):
    from bagheeraview.core import faiss_worker

    paths = _make_files(tmp_path, ["a.png", "b.png"])
    stopped = threading.Event()

    class StoppingConnection(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            result = super().execute(sql, parameters)
            if sql.startswith("INSERT OR REPLACE INTO embeddings"):
                stopped.set()
            return result

    conn = sqlite3.connect(":memory:", factory=StoppingConnection)
    try:
        conn.execute("CREATE TABLE embeddings (path TEXT PRIMARY KEY, mtime REAL, embedding BLOB)")
        faiss_worker.ensure_generation_table(conn)
        entries = [(p, b"vector", 0,
                    faiss_worker._embedding_file_stamp(p)) for p in paths]
        assert not faiss_worker._store_embedding_batch(
            conn, entries, lambda: not stopped.is_set())
        assert conn.execute("SELECT path FROM embeddings").fetchall() == []
        assert conn.execute("SELECT path FROM embedding_file_states").fetchall() == []
    finally:
        conn.close()


def test_hardlinked_paths_are_scanned_once_and_not_reanalyzed(
        tmp_path, monkeypatch, _hash_counter):
    """Two hardlinks of one file must not ping-pong in the per-inode cache."""
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first = str(tmp_path / "a" / "img.png")
    Image.new("RGB", (9, 8), "red").save(first)
    second = str(tmp_path / "b" / "img.png")
    os.link(first, second)
    other = str(tmp_path / "a" / "other.png")
    Image.new("RGB", (9, 8), "blue").save(other)
    cache = _make_cache(tmp_path)
    try:
        worker = DuplicateDetector([second, other, first], cache,
                                   SimpleNamespace(get_pool=_InlinePool),
                                   threshold=90, color_check=False)
        results = []
        worker.duplicates_found.connect(results.extend)
        worker.run()
        links = {first, second}
        assert not any({str(r.path1), str(r.path2)} == links for r in results)
        # Repeating with any order of the same paths does nothing.
        assert _scan_query_count(cache, [first, other, second]) == (0, 0)
        assert _scan_query_count(cache, [second, first, other]) == (0, 0)
    finally:
        cache.lmdb_close()


def test_replaced_files_do_not_produce_repeated_pairs(tmp_path, monkeypatch):
    """Hash entries of a replaced inode must not duplicate pairs."""
    import struct
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = [str(tmp_path / f"{name}.png") for name in ("a", "b")]
    for path in paths:
        Image.new("RGB", (9, 8), "red").save(path)
    cache = _make_cache(tmp_path)
    try:
        # Simulate the entries left by older versions of both files: same
        # path and hash under an inode that no longer exists.
        for index, path in enumerate(paths):
            st = os.stat(path)
            cache.add_hash_for_path(path, "0" * 16, st.st_mtime, st.st_dev,
                                    struct.pack('Q', 10 ** 9 + index))
        worker = DuplicateDetector(paths, cache,
                                   SimpleNamespace(get_pool=_InlinePool),
                                   threshold=90, color_check=False,
                                   force_full=True)
        results = []
        worker.duplicates_found.connect(results.extend)
        worker.run()
        assert len(results) == 1
        stale = cache.get_files_for_hash(cache._hash_str_to_bytes("0" * 16))
        assert sorted(entry[0] for entry in stale) == sorted(paths)
        assert all(entry[2] == struct.pack('Q', os.stat(entry[0]).st_ino)
                   for entry in stale)
    finally:
        cache.lmdb_close()


def test_get_exception_scores_returns_pairs_among_paths(tmp_path):
    """Only ignored pairs whose two files are requested are returned."""
    a, b, c = _make_files(tmp_path, ["a.png", "b.png", "c.png"])
    cache = _make_cache(tmp_path)
    try:
        assert cache.mark_as_exception(a, b, True, similarity=93)
        assert cache.mark_as_exception(b, c, True)
        scores = cache.get_exception_scores([a, b, c])
        assert scores == {frozenset((a, b)): 93.0, frozenset((b, c)): None}
        assert cache.get_exception_scores([a, c]) == {}
    finally:
        cache.lmdb_close()


@pytest.mark.parametrize("cancel_subset", [False, True])
def test_subset_scan_does_not_force_reanalysis_of_all_files(
        tmp_path, monkeypatch, _hash_counter, cancel_subset):
    """All files -> current location (13 files) -> all files again."""
    from bagheeraview.core import duplicatecache

    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "vectors.db"))
    paths = [str(tmp_path / f"{index:02}.png") for index in range(20)]
    for path in paths:
        Image.new("RGB", (9, 8), "red").save(path)
    cache = _make_cache(tmp_path)
    try:
        assert _scan_query_count(cache, paths)[0] == 20
        if cancel_subset:
            subset = DuplicateDetector(paths[:3], cache, MagicMock(),
                                       color_check=False)
            original = cache.get_all_pending_duplicates

            def cancel(*args, **kwargs):
                subset._is_running = False
                return original(*args, **kwargs)

            with patch.object(cache, "get_all_pending_duplicates", side_effect=cancel):
                subset.run()
        else:
            # A subset scan whose size is not smaller than the change set
            # must not replace the record of the whole collection.
            extra = str(tmp_path / "new.png")
            Image.new("RGB", (9, 8), "blue").save(extra)
            assert _scan_query_count(cache, paths[:3] + [extra]) == (1, 1)
        assert _scan_query_count(cache, paths) == (0, 0)
        assert len(cache.get_all_pending_duplicates(set(paths))) == 190
    finally:
        cache.lmdb_close()


def test_scan_covering_all_existing_files_refreshes_record(tmp_path):
    paths = _make_files(tmp_path, ["a.png", "b.png", "c.png"])
    cache = _make_cache(tmp_path)
    try:
        for path in paths:
            cache.add_hash_for_path(path, "0" * 16, os.path.getmtime(path))
        DuplicateDetector(paths, cache, MagicMock(), color_check=False).run()
        os.remove(paths[2])
        DuplicateDetector(paths[:2], cache, MagicMock(), color_check=False).run()
        assert len(cache.get_completed_scan_snapshot(90)[0]) == 2
        assert cache.get_partial_scan_paths() == {}
    finally:
        cache.lmdb_close()


def test_ctime_only_change_reuses_hash_but_rechecks_pairs(
        tmp_path, monkeypatch, _hash_counter):
    """Tag/rating/chmod edits change ctime only: no rehash, pairs rechecked."""
    from bagheeraview.core import duplicatecache

    embedding_db = tmp_path / "vectors.db"
    monkeypatch.setattr(duplicatecache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(embedding_db))
    paths = [str(tmp_path / f"{index}.png") for index in range(3)]
    for path in paths:
        Image.new("RGB", (9, 8), "red").save(path)
    with sqlite3.connect(embedding_db) as conn:
        conn.execute("CREATE TABLE embeddings (path TEXT PRIMARY KEY, "
                     "embedding BLOB)")
        conn.executemany("INSERT INTO embeddings VALUES (?, x'00')",
                         [(path,) for path in paths])
    cache = _make_cache(tmp_path)
    try:
        assert _scan_query_count(cache, paths) == (3, 3)
        # Metadata-only change: ctime changes, mtime and size do not.
        os.chmod(paths[0], os.stat(paths[0]).st_mode ^ 0o100)
        queries, hashed = _scan_query_count(cache, paths)
        assert hashed == 0
        assert queries == 1
        with sqlite3.connect(embedding_db) as conn:
            kept = {row[0] for row in conn.execute("SELECT path FROM embeddings")}
        assert kept == set(paths)

        # Content change that preserves mtime (size differs): rehashed.
        stat = os.stat(paths[1])
        Image.new("RGB", (18, 16), "blue").save(paths[1])
        os.utime(paths[1], ns=(stat.st_atime_ns, stat.st_mtime_ns))
        queries, hashed = _scan_query_count(cache, paths)
        assert hashed == 1
        with sqlite3.connect(embedding_db) as conn:
            kept = {row[0] for row in conn.execute("SELECT path FROM embeddings")}
        assert kept == set(paths) - {paths[1]}
    finally:
        cache.lmdb_close()


def test_vectorized_bktree_query_matches_tree_walk(tmp_path):
    import random
    rng = random.Random(1)
    cache = _make_cache(tmp_path)
    try:
        hashes = [f"{rng.getrandbits(64):016x}" for _ in range(300)]
        base = int(hashes[0], 16)
        # Near neighbours of one hash, so small radii also have matches
        hashes += [f"{base ^ (1 << bit):016x}" for bit in range(0, 64, 7)]
        for index, hash_str in enumerate(hashes):
            path = tmp_path / f"{index}.png"
            path.write_bytes(b"x")
            cache.add_hash_for_path(str(path), hash_str, os.path.getmtime(path))
        for query in hashes[:20] + ["0" * 16]:
            for radius in (0, 1, 6, 20):
                fast = cache.persistent_bktree_query(query, radius)
                walk = cache._persistent_bktree_walk(
                    cache._hash_str_to_bytes(query), radius)
                assert sorted(fast) == sorted(walk)
        # The index follows later additions
        extra = tmp_path / "extra.png"
        extra.write_bytes(b"x")
        cache.add_hash_for_path(str(extra), "f" * 16, os.path.getmtime(extra))
        assert (cache._hash_str_to_bytes("f" * 16), 0) in \
            cache.persistent_bktree_query("f" * 16, 0)
    finally:
        cache.lmdb_close()
