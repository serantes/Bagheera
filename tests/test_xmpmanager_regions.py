"""Regions written to the XMP data read back as they were given."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from bagheeraview.core import xmpmanager
from bagheeraview.core.regionbrowser import _find_raw_region
from bagheeraview.core.regionutils import regions_from_dicts
from bagheeraview.core.xmpmanager import XmpManager

UNNAMED = {"type": "Face", "x": 0.3, "y": 0.3, "w": 0.2, "h": 0.2}
NAMED = {"name": "Joe", "type": "Face", "x": 0.7, "y": 0.7, "w": 0.2, "h": 0.2}


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def photo(qapp, tmp_path):
    if not xmpmanager.exiv2:
        pytest.skip("exiv2 is not available")
    path = str(tmp_path / "photo.jpg")
    image = QImage(32, 32, QImage.Format_RGB32)
    image.fill(Qt.white)
    assert image.save(path, "JPEG")
    return path


def test_unnamed_region_reads_back_as_the_index_has_it(photo):
    notified = []

    def listener(_path, regions):
        notified.append(regions)

    xmpmanager.add_regions_saved_listener(listener)
    try:
        assert XmpManager.save_regions(photo, [UNNAMED, NAMED])
    finally:
        xmpmanager.remove_regions_saved_listener(listener)

    loaded = XmpManager.load_regions(photo, strict=True)
    assert "name" not in loaded[0]
    assert loaded[1]["name"] == "Joe"
    # The region index is built from the notified regions: it matches the
    # file, so the region browser finds the unnamed region to rename it.
    indexed = regions_from_dicts(notified[0])
    assert indexed == regions_from_dicts(loaded)
    assert _find_raw_region(loaded, indexed[0]) == 0


def test_empty_name_is_kept(photo):
    assert XmpManager.save_regions(photo, [dict(UNNAMED, name="")])

    assert XmpManager.load_regions(photo, strict=True)[0]["name"] == ""
