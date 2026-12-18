"""The pixels of a candidate pair lower its perceptual hash similarity.

A 64-bit dHash only sees a 9x8 grey thumbnail: two photos of a burst often
have the same one and were stored as 100 % equal. The hashes maintenance
calculates those pairs again.
"""
import os
import sqlite3
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageOps

pytest.importorskip("imagehash")

from bagheeraview.core import duplicatecache  # noqa: E402
from bagheeraview.core.duplicatecache import (  # noqa: E402
    DuplicateCache, DuplicateDetector, HashesMaintenance,
    compute_image_signature, pixel_similarity, verified_hash_similarity)


def _photo(size=(400, 300)):
    """An image with a gradient and some shapes, like a simple photo."""
    width, height = size
    x = np.linspace(0, 255, width, dtype=np.float32)
    y = np.linspace(0, 255, height, dtype=np.float32)[:, None]
    data = np.stack([np.broadcast_to(x, (height, width)),
                     np.broadcast_to(y, (height, width)),
                     (np.broadcast_to(x, (height, width)) + y) / 2], axis=-1)
    image = Image.fromarray(data.astype(np.uint8), "RGB")
    draw = ImageDraw.Draw(image)
    draw.ellipse((60, 60, 180, 200), fill=(200, 40, 40))
    draw.rectangle((250, 50, 350, 250), fill=(30, 30, 120))
    return image


@pytest.fixture
def images(tmp_path):
    """Paths of a photo, a resized copy, a small edit and a mirrored one."""
    folder = tmp_path / "photos"
    folder.mkdir()
    base = _photo()
    edited = base.copy()
    ImageDraw.Draw(edited).rectangle((290, 110, 314, 134), fill=(250, 250, 250))
    found = {}
    for name, image in (("base", base),
                        ("copy", base.resize((200, 150), Image.LANCZOS)),
                        ("edited", edited),
                        ("mirrored", ImageOps.mirror(base)),
                        ("inverted", ImageOps.invert(base))):
        path = folder / f"{name}.png"
        image.save(path)
        found[name] = str(path)
    return found


def _score(images, first, second, hash_similarity=100):
    return verified_hash_similarity(
        hash_similarity, compute_image_signature(images[first]),
        compute_image_signature(images[second]))


def test_copies_stay_at_100(images):
    assert _score(images, "base", "copy") == 100


def test_a_small_change_is_not_100(images):
    # Even a high contrast one, like a watermark, is still a duplicate.
    assert 90 <= _score(images, "base", "edited") < 100


def test_another_layout_is_not_a_duplicate(images):
    assert _score(images, "base", "mirrored") < 80


def test_other_colors_are_rejected(images):
    assert _score(images, "base", "inverted") is None


def test_the_hash_similarity_is_an_upper_bound(images):
    assert _score(images, "base", "copy", hash_similarity=93) == 93


def test_an_unreadable_image_keeps_the_hash_similarity(images, tmp_path):
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not an image")
    assert compute_image_signature(str(broken)) is None
    assert verified_hash_similarity(
        96, compute_image_signature(images["base"]), None) == 96


def test_the_mean_brightness_does_not_count():
    pixels = np.tile(np.arange(64, dtype=np.uint8), (64, 1))
    assert pixel_similarity(pixels, pixels + 40) == 100


def test_the_detector_lowers_or_rejects_candidates(images):
    detector = DuplicateDetector([], MagicMock(), MagicMock(), threshold=90)
    assert detector._verify_candidate(images["base"], images["copy"], 100) == 100
    assert detector._verify_candidate(
        images["base"], images["edited"], 100) < 100
    assert detector._verify_candidate(
        images["base"], images["mirrored"], 100) is None


def test_the_detector_check_can_be_disabled(images):
    detector = DuplicateDetector([], MagicMock(), MagicMock(), threshold=90,
                                 color_check=False)
    assert detector._verify_candidate(
        images["base"], images["mirrored"], 100) == 100


@pytest.fixture
def cache(tmp_path, monkeypatch):
    from bagheeraview.core import embeddingcache

    monkeypatch.setattr(embeddingcache, "FAISS_EMBEDDINGS_DB_PATH",
                        str(tmp_path / "embeddings.db"))
    with patch.object(duplicatecache, "DUPLICATE_CACHE_PATH",
                      str(tmp_path / "db")):
        cache = DuplicateCache()
    yield cache
    cache.lmdb_close()


def _maintenance(cache, **thresholds):
    finished, cleanup, errors = [], [], []
    worker = HashesMaintenance(cache, **thresholds)
    worker.maintenance_finished.connect(
        lambda removed, rescored: finished.append((removed, rescored)))
    worker.ignored_cleanup_found.connect(
        lambda stale, unneeded: cleanup.append((stale, unneeded)))
    worker.maintenance_failed.connect(errors.append)
    worker.run()
    assert not errors
    stale, unneeded = cleanup[0] if cleanup else ({}, {})
    return finished[0] + (stale, unneeded)


def _scores(pairs):
    return {tuple(sorted(os.path.basename(path)
                         for path in value.decode().split("|")[:2])):
            value.decode().split("|")[2]
            for value, _sides in pairs.values()}


def test_maintenance_rescores_and_reports_ignored_pairs(cache, images):
    cache.mark_as_exception(images["base"], images["mirrored"], True,
                            similarity=100)
    cache.mark_as_exception(images["base"], images["copy"], True,
                            similarity=100)
    cache.mark_as_exception(images["base"], images["edited"], True,
                            similarity=91)

    removed, rescored, stale, unneeded = _maintenance(cache, threshold=90)

    assert (removed, rescored, stale) == (0, 1, {})
    scores = _scores(cache.stored_pairs()[1])
    assert int(scores[("base.png", "mirrored.png")]) < 80
    assert scores[("base.png", "copy.png")] == "100"
    assert scores[("base.png", "edited.png")] == "91"
    assert set(_scores(unneeded)) == {("base.png", "mirrored.png")}
    assert cache.remove_pairs(unneeded, ignored=True) == 1
    assert len(cache.stored_pairs()[1]) == 2


def test_maintenance_only_rescores_without_a_threshold(cache, images):
    cache.mark_as_exception(images["base"], images["mirrored"], True,
                            similarity=100)

    _removed, rescored, _stale, unneeded = _maintenance(cache)

    assert (rescored, unneeded) == (1, {})
    # Nothing is left to calculate again.
    assert _maintenance(cache)[1] == 0


def _store_vectors(database, vectors):
    conn = sqlite3.connect(database)
    conn.execute("CREATE TABLE embeddings "
                 "(path TEXT PRIMARY KEY, mtime REAL, embedding BLOB)")
    conn.executemany("INSERT INTO embeddings VALUES (?, 0, ?)",
                     [(path, np.asarray(vector, np.float32).tobytes())
                      for path, vector in vectors.items()])
    conn.commit()
    conn.close()


@pytest.mark.parametrize("cosine, kept", [(None, True), (0.955, True),
                                          (0.5, False)])
def test_maintenance_keeps_what_the_ai_search_finds(
        cache, images, cosine, kept):
    from bagheeraview.core import embeddingcache

    if cosine is not None:
        _store_vectors(embeddingcache.FAISS_EMBEDDINGS_DB_PATH, {
            images["base"]: [1.0, 0.0],
            images["mirrored"]: [cosine, (1 - cosine ** 2) ** 0.5]})
    cache.mark_as_exception(images["base"], images["mirrored"], True,
                            similarity=100)

    *_, unneeded = _maintenance(cache, threshold=90, ai_threshold=80)

    assert (not unneeded) == kept
    score = _scores(cache.stored_pairs()[1])[("base.png", "mirrored.png")]
    if cosine == 0.955:
        assert score == "95"  # The AI similarity, as for an AI-only pair.
    else:
        assert int(score) < 80


def test_maintenance_rescores_pending_pairs(cache, images):
    cache.mark_as_pending(images["base"], images["mirrored"], True,
                          similarity=100)
    cache.mark_as_pending(images["base"], images["edited"], True,
                          similarity=100, method="both", ai_similarity=99)
    cache.mark_as_pending(images["base"], images["copy"], True,
                          similarity=100)

    removed, rescored, _stale, _unneeded = _maintenance(cache, threshold=99)

    assert (removed, rescored) == (1, 1)
    pending = {tuple(sorted(os.path.basename(path)
                            for path in value.decode().split("|")[:2])):
               value.decode().split("|")[2:]
               for value, _sides in cache.stored_pairs()[0].values()}
    assert set(pending) == {("base.png", "copy.png"),
                            ("base.png", "edited.png")}
    assert pending[("base.png", "copy.png")][0] == "100"
    # Below the threshold by hash, it is left to the AI search.
    sim, _ts, method, ai_sim = pending[("base.png", "edited.png")]
    assert (sim, method, ai_sim) == ("", "ai", "99")


def test_maintenance_reads_verified_copies_only_when_they_change(
        cache, images):
    cache.mark_as_exception(images["base"], images["copy"], True,
                            similarity=100)
    cache.mark_as_pending(images["copy"], images["edited"], True,
                          similarity=100)
    read = []

    def counting(path, with_hash=False):
        read.append(os.path.basename(path))
        return compute_image_signature(path, with_hash=with_hash)

    with patch.object(duplicatecache, "compute_image_signature", counting):
        assert _maintenance(cache, threshold=90)[1] == 1
        assert sorted(read) == ["base.png", "copy.png", "edited.png"]
        assert set(cache.pixel_verified_pairs()) == {
            (images["base"], images["copy"])}

        read.clear()
        assert _maintenance(cache, threshold=90)[1] == 0
        assert read == []

        # A changed file is read again, and the pair is still verified.
        _photo().save(images["base"])
        os.utime(images["base"], ns=(1, 1))
        assert _maintenance(cache, threshold=90)[1] == 0
        assert sorted(read) == ["base.png", "copy.png"]
        assert set(cache.pixel_verified_pairs()) == {
            (images["base"], images["copy"])}

        # A pair that is no longer stored is forgotten.
        cache.remove_pairs(cache.stored_pairs()[1], ignored=True)
        read.clear()
        _maintenance(cache, threshold=90)
        assert read == [] and cache.pixel_verified_pairs() == {}
