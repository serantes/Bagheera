"""Hashes maintenance never forgets the images of an unmounted drive."""
import os
import shutil
from unittest.mock import patch

import pytest

pytest.importorskip("imagehash")

from bagheeraview.core.duplicatecache import DuplicateCache  # noqa: E402


def _paths(cache):
    return {path for entries in cache.get_all_hashes_with_paths().values()
            for path, _dev, _inode in entries}


def test_clean_stale_hashes_keeps_unavailable_folders(tmp_path):
    photos = tmp_path / "library" / "photos"
    photos.mkdir(parents=True)
    kept = photos / "kept.jpg"
    deleted = photos / "deleted.jpg"
    # An unmounted drive usually leaves an empty mount point...
    unmounted = tmp_path / "library" / "unmounted"
    unmounted.mkdir()
    offline = unmounted / "a.jpg"
    # ... or no folder at all.
    vanished_folder = tmp_path / "library" / "vanished"
    vanished_folder.mkdir()
    vanished = vanished_folder / "b.jpg"
    images = (kept, deleted, offline, vanished)
    for image in images:
        image.write_bytes(b"image")

    with patch("bagheeraview.core.duplicatecache.DUPLICATE_CACHE_PATH",
               str(tmp_path / "db")):
        cache = DuplicateCache()
    try:
        for index, image in enumerate(images):
            cache.add_hash_for_path(str(image), f"{index:016x}",
                                    os.path.getmtime(image))
        deleted.unlink()
        offline.unlink()
        shutil.rmtree(vanished_folder)

        assert cache.clean_stale_hashes() == 1

        assert _paths(cache) == {str(kept), str(offline), str(vanished)}
    finally:
        cache.lmdb_close()
