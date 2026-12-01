"""Region thumbnails: cropping, orientation, sizes and the cache."""
import time

import pytest
from PIL import Image
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from bagheeraview.core.regioncrops import (
    RegionCropCache, crop_box_pixels, decode_scale, generate_region_crops,
    region_crop_key, region_thumbnail_margin)
from bagheeraview.core.regionutils import regions_from_dicts


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _regions(*boxes):
    return regions_from_dicts(
        [{"name": f"R{i}", "type": "Face", "x": x, "y": y, "w": w, "h": h}
         for i, (x, y, w, h) in enumerate(boxes)])


@pytest.fixture
def halves_image(tmp_path):
    """A 4000x2000 JPEG: red left half, blue right half."""
    image = Image.new("RGB", (4000, 2000), (255, 0, 0))
    image.paste((0, 0, 255), (2000, 0, 4000, 2000))
    path = tmp_path / "halves.jpg"
    image.save(path, quality=92)
    return str(path)


def _center_color(image):
    color = image.pixelColor(image.width() // 2, image.height() // 2)
    return color.red(), color.green(), color.blue()


def test_crop_box_pixels_clamps_and_applies_margin():
    region = _regions((0.5, 0.5, 0.2, 0.4))[0]
    assert crop_box_pixels(region, 1000, 500) == (400, 150, 200, 200)
    # 25 % on each side: 1.5 times the region size.
    assert crop_box_pixels(region, 1000, 500, 25) == (350, 100, 300, 300)
    edge = _regions((0.05, 0.5, 0.1, 0.1))[0]
    assert crop_box_pixels(edge, 1000, 500, 50)[0] == 0
    assert crop_box_pixels(region, 0, 500) is None


def test_decode_scale_keeps_enough_pixels_for_every_region():
    big, small = _regions((0.5, 0.5, 0.5, 0.5), (0.2, 0.2, 0.05, 0.05))
    assert decode_scale([big], 4000, 2000, size=512) == pytest.approx(0.256)
    # The small region needs the full resolution.
    assert decode_scale([big, small], 4000, 2000, size=512) == 1.0
    assert decode_scale([], 4000, 2000) == 1.0


def test_generate_region_crops_sizes_and_content(qapp, halves_image):
    small, large = _regions((0.25, 0.5, 0.1, 0.2), (0.75, 0.5, 0.5, 1.0))
    crops = generate_region_crops(halves_image, [small, large])
    # Small regions keep their size (never enlarged).
    assert (crops[small.geom].width(), crops[small.geom].height()) == (400, 400)
    assert _center_color(crops[small.geom])[0] > 200
    # Large regions are reduced to 512 px keeping their aspect ratio.
    assert (crops[large.geom].width(), crops[large.geom].height()) == (512, 512)
    assert _center_color(crops[large.geom])[2] > 200


def test_generate_region_crops_keeps_aspect_ratio(qapp, halves_image):
    wide = _regions((0.5, 0.5, 0.8, 0.2))[0]
    crop = generate_region_crops(halves_image, [wide])[wide.geom]
    assert crop.width() == 512
    assert crop.height() == round(512 * 400 / 3200)


def test_generate_region_crops_follows_exif_orientation(qapp, tmp_path):
    # Stored portrait with the bottom half blue; orientation 6 rotates it
    # 90 degrees clockwise, so the blue half is shown on the left, which
    # is where the viewer draws the region.
    stored = Image.new("RGB", (2000, 4000), (255, 0, 0))
    stored.paste((0, 0, 255), (0, 2000, 2000, 4000))
    exif = Image.Exif()
    exif[274] = 6
    path = tmp_path / "oriented.jpg"
    stored.save(path, quality=92, exif=exif.tobytes())
    left = _regions((0.25, 0.5, 0.1, 0.2))[0]
    crop = generate_region_crops(str(path), [left])[left.geom]
    assert (crop.width(), crop.height()) == (400, 400)
    assert _center_color(crop)[2] > 200


def test_generate_region_crops_unreadable_file(qapp, tmp_path):
    path = tmp_path / "broken.jpg"
    path.write_bytes(b"not an image")
    assert generate_region_crops(str(path), _regions((0.5, 0.5, 0.2, 0.2))) == {}


def test_margin_setting_is_clamped():
    assert region_thumbnail_margin({}) == 0
    assert region_thumbnail_margin({"region_thumbnail_margin": 10}) == 10
    assert region_thumbnail_margin({"region_thumbnail_margin": 500}) == 50
    assert region_thumbnail_margin({"region_thumbnail_margin": "x"}) == 0


def test_crop_key_does_not_depend_on_the_name():
    first = _regions((0.5, 0.5, 0.2, 0.2))[0]
    renamed = regions_from_dicts([{"name": "Other", "x": 0.5, "y": 0.5,
                                   "w": 0.2, "h": 0.2}])[0]
    assert region_crop_key("1-ab", first.geom, 0) == \
        region_crop_key("1-ab", renamed.geom, 0)
    assert region_crop_key("1-ab", first.geom, 0) != \
        region_crop_key("1-ab", first.geom, 10)


class FakeStore:
    """In-memory replacement of the LMDB region thumbnail storage."""

    def __init__(self):
        self.crops = {}
        self.reads = 0

    def get_region_crop(self, key):
        self.reads += 1
        return self.crops.get(key)

    def set_region_crop(self, key, mtime, path, data):
        self.crops[key] = (mtime, path, data)


def _wait_for(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    return predicate()


def test_crop_cache_generates_stores_and_reuses(qapp, halves_image):
    store = FakeStore()
    pool = QThreadPool()
    cache = RegionCropCache(store, pool)
    region = _regions((0.25, 0.5, 0.1, 0.2))[0]
    key = region_crop_key("1-aa", region.geom, 0)
    ready = []
    cache.crop_ready.connect(ready.append)
    try:
        assert cache.get(key, halves_image, 100.0, region) is None
        assert _wait_for(lambda: ready == [key])
        image = cache.get(key, halves_image, 100.0, region)
        assert image is not None and image.width() == 400
        assert store.crops[key][0] == 100.0

        # A new cache (next session) decodes the stored thumbnail instead
        # of cropping the image again.
        second = RegionCropCache(store, pool)
        ready.clear()
        second.crop_ready.connect(ready.append)
        assert second.get(key, halves_image, 100.0, region) is None
        assert _wait_for(lambda: ready == [key])
        assert second.get(key, halves_image, 100.0, region).width() == 400

        # A changed image (new mtime) is cropped again.
        ready.clear()
        assert second.get(key, halves_image, 200.0, region) is None
        assert _wait_for(lambda: ready == [key])
        assert store.crops[key][0] == 200.0
    finally:
        cache.stop()
        pool.waitForDone()


def test_crop_cache_remembers_failures(qapp, tmp_path):
    path = tmp_path / "broken.jpg"
    path.write_bytes(b"broken")
    pool = QThreadPool()
    cache = RegionCropCache(None, pool)
    region = _regions((0.5, 0.5, 0.2, 0.2))[0]
    ready = []
    cache.crop_ready.connect(ready.append)
    try:
        assert cache.get("k", str(path), 1.0, region) is None
        assert _wait_for(lambda: ready == ["k"])
        assert cache.has("k", 1.0)
        # The failure is not requested again on every paint.
        assert cache.get("k", str(path), 1.0, region) is None
        assert not cache.is_pending("k")
    finally:
        cache.stop()
        pool.waitForDone()


def test_crop_cache_clear_discards_running_results(qapp, halves_image):
    pool = QThreadPool()
    cache = RegionCropCache(None, pool)
    region = _regions((0.25, 0.5, 0.1, 0.2))[0]
    try:
        cache.get("k", halves_image, 1.0, region)
        QApplication.processEvents()  # Dispatch the job.
        cache.clear()
        pool.waitForDone()
        QApplication.processEvents()
        assert not cache.has("k", 1.0)
    finally:
        cache.stop()
        pool.waitForDone()
