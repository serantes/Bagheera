"""The duplicate cache follows the files the application renames or deletes.

Both operations reach the cache after the file system change, when the old
path no longer exists, so its identity cannot be read from the file.
"""
import os
import struct
from unittest.mock import MagicMock, patch

import pytest

pytest.importorskip("imagehash")

from bagheeraview.core.duplicatecache import DuplicateCache  # noqa: E402


@pytest.fixture
def cache(tmp_path):
    with patch("bagheeraview.core.duplicatecache.DUPLICATE_CACHE_PATH",
               str(tmp_path / "db")):
        duplicate_cache = DuplicateCache()
    try:
        yield duplicate_cache
    finally:
        duplicate_cache.lmdb_close()


def _image(folder, name, data):
    path = folder / name
    path.write_bytes(data)
    return str(path)


def _identity(path):
    st = os.stat(path)
    return st.st_dev, struct.pack('Q', st.st_ino)


def _stored_path(cache, identity):
    return cache.get_hash_and_path(*identity)[2]


@pytest.fixture
def images(tmp_path, cache):
    folder = tmp_path / "photos"
    folder.mkdir()
    paths = [_image(folder, f"{name}.jpg", os.urandom(64)) for name in "abc"]
    for index, path in enumerate(paths):
        cache.add_hash_for_path(path, f"{index + 1:016x}",
                                os.path.getmtime(path))
    return paths


def test_rename_entry_follows_a_file_renamed_before_the_call(cache, images):
    a, b, c = images
    assert cache.mark_as_pending(a, b, True, similarity=97)
    assert cache.mark_as_exception(a, c, True, similarity=91)
    renamed = os.path.join(os.path.dirname(a), "renamed.jpg")
    os.rename(a, renamed)

    assert cache.rename_entry(a, renamed)

    assert _stored_path(cache, _identity(renamed)) == renamed
    pending = cache.get_all_pending_duplicates(scan_paths=[renamed, b])
    assert [{str(d.path1), str(d.path2)} for d in pending] == [{renamed, b}]
    assert cache.get_exception_scores([renamed, b, c]) == {
        frozenset((renamed, c)): 91.0}


def test_rename_entry_reads_a_fresh_entry_after_reopening(cache, images, tmp_path):
    a = images[0]
    renamed = os.path.join(os.path.dirname(a), "renamed.jpg")
    os.rename(a, renamed)
    assert cache.rename_entry(a, renamed)
    cache._hash_cache.clear()  # Read it back from LMDB.

    assert _stored_path(cache, _identity(renamed)) == renamed
    # The reverse index still finds the file by its hash.
    files = cache.get_files_for_hash(cache._hash_str_to_bytes(f"{1:016x}"))
    assert [path for path, _dev, _inode in files] == [renamed]


def test_rename_entry_ignores_unknown_files(cache, tmp_path):
    path = _image(tmp_path, "new.jpg", b"x")
    assert not cache.rename_entry(str(tmp_path / "old.jpg"), path)


def test_forget_files_removes_the_entries_of_deleted_files(cache, images):
    a, b, c = images
    assert cache.mark_as_pending(a, b, True, similarity=97)
    assert cache.mark_as_exception(b, c, True, similarity=91)
    identity = _identity(b)
    os.remove(b)

    assert cache.forget_files({b: None}) == 1

    assert cache.get_hash_and_path(*identity) == (None, 0, None)
    assert cache.check_reverse_index_integrity()["orphans"] == 0
    assert cache.get_all_pending_duplicates(scan_paths=[a, b]) == []
    assert cache.get_all_exceptions_set() == set()
    # The other files keep their entries.
    assert _stored_path(cache, _identity(a)) == a
    assert _stored_path(cache, _identity(c)) == c


def test_forget_files_uses_the_given_identities(cache, images):
    b = images[1]
    st = os.stat(b)
    os.remove(b)
    cache._identities_by_path = MagicMock(side_effect=AssertionError)

    assert cache.forget_files({b: (st.st_dev, st.st_ino)}) == 1


def test_forget_files_keeps_an_entry_whose_inode_was_reused(cache, images):
    b = images[1]
    identity = _identity(b)
    # The identity given for another (deleted) path now belongs to b.
    assert cache.forget_files({b + ".old": identity}) == 0
    assert _stored_path(cache, identity) == b


def test_deleting_images_forgets_them_in_the_duplicate_cache(images):
    """MainWindow._forget_paths gives the identities it keeps."""
    from types import SimpleNamespace
    from bagheeraview.core import app

    a, b, c = images
    st = os.stat(b)
    duplicate_cache = MagicMock()
    window = SimpleNamespace(
        duplicate_cache=duplicate_cache,
        found_items_data=[(path, None, 0.0, [], 0, os.stat(path).st_ino,
                           os.stat(path).st_dev) for path in images],
        _path_to_model_index={}, thumbnail_model=MagicMock(),
        _known_paths=set(images), proxy_model=MagicMock(),
        _group_info_cache={}, _visible_paths_cache=None)
    os.remove(b)
    with patch.object(app, "remove_face_sources"), \
            patch.object(app.QApplication, "topLevelWidgets", return_value=[]):
        app.MainWindow._forget_paths(window, [b])

    duplicate_cache.forget_files.assert_called_once_with(
        {b: (st.st_dev, st.st_ino)})
    assert [item[0] for item in window.found_items_data] == [a, c]
