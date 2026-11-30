"""The thumbnail delegate reuses its size hint and asks for generated tiers."""
from types import SimpleNamespace

from PySide6.QtCore import QRect
from PySide6.QtGui import QFont, QImage, QPainter, QPixmapCache, QStandardItem
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem, QWidget

from bagheeraview.core import app
from bagheeraview.core.constants import (
    APP_CONFIG, ITEM_TYPE_ROLE, MTIME_ROLE, PATH_ROLE)


class _Window(QWidget):
    def __init__(self, cache=None):
        super().__init__()
        self.current_thumb_size = 160
        self._current_thumb_tier = 128
        self.cache = cache
        self.request_gps_status = lambda *_args: None


def test_size_hint_is_cached_until_settings_or_font_change(monkeypatch):
    QApplication.instance() or QApplication([])
    window = _Window()
    delegate = app.ThumbnailDelegate(window)
    computed = []
    original = delegate._thumbnail_size_hint

    def counting():
        computed.append(1)
        return original()

    monkeypatch.setattr(delegate, "_thumbnail_size_hint", counting)
    first = delegate.sizeHint(None, None)
    assert delegate.sizeHint(None, None) == first
    assert len(computed) == 1

    monkeypatch.setitem(APP_CONFIG, "thumbnails_tags_lines", 4)
    taller = delegate.sizeHint(None, None)
    assert taller.height() > first.height()
    assert len(computed) == 2

    # The configured point sizes override the font's, but any other font
    # change (e.g. the family) may change the metrics: recompute.
    font = QFont(window.font())
    font.setBold(not font.bold())
    window.setFont(font)
    delegate.sizeHint(None, None)
    assert len(computed) == 3

    window.current_thumb_size = 256
    assert delegate.sizeHint(None, None).width() == 266


def test_paint_requests_the_generated_tier():
    QApplication.instance() or QApplication([])
    QPixmapCache.clear()
    requests = []
    image = QImage(128, 96, QImage.Format_RGB32)
    image.fill(0)
    cache = SimpleNamespace(
        get_available_tier=lambda path, size, mtime: requests.append(size) or 0,
        get_thumbnail=lambda path, requested_size, **_kw: (
            requests.append(requested_size)
            or SimpleNamespace(image=image, tier=128)))
    window = _Window(cache)
    delegate = app.ThumbnailDelegate(window)
    item = QStandardItem("a.jpg")
    item.setData("thumbnail", ITEM_TYPE_ROLE)
    item.setData("/photos/a.jpg", PATH_ROLE)
    item.setData(1.0, MTIME_ROLE)
    model = app.QStandardItemModel()
    model.appendRow(item)
    target = QImage(300, 300, QImage.Format_ARGB32)
    painter = QPainter(target)
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, 170, 260)
    try:
        delegate.paint(painter, option, model.index(0, 0))
    finally:
        painter.end()

    assert requests == [128, 128]
