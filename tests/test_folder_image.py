"""A folder is drawn with the image its .directory file gives it."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QRect, QThreadPool
from PySide6.QtGui import (
    QColor, QImage, QPainter, QPixmapCache, QStandardItem, QStandardItemModel)
from PySide6.QtWidgets import (
    QApplication, QListView, QStyleOptionViewItem, QWidget)

from bagheeraview.core import app
from bagheeraview.core.constants import ITEM_TYPE_ROLE, MTIME_ROLE, PATH_ROLE
from bagheeraview.core.imagescanner import folder_image_path


def _write(folder, text):
    (folder / ".directory").write_text(text, encoding="utf-8")


@pytest.mark.parametrize("icon", [
    "./my cover.png", "{folder}/my cover.png", "./my\\scover.png"])
def test_image_file_of_the_folder(tmp_path, icon):
    (tmp_path / "my cover.png").touch()
    _write(tmp_path, "[Dolphin]\nIcon=./other.png\n\n[Desktop Entry]\n"
           f"Name=x\nIcon={icon.format(folder=tmp_path)}\n")
    assert folder_image_path(str(tmp_path)) == str(tmp_path / "my cover.png")


@pytest.mark.parametrize("text", [
    "", "[Desktop Entry]\nIcon=\n", "[Desktop Entry]\nIcon=folder-red\n",
    "[Desktop Entry]\nIcon=./missing.png\n", "[Desktop Entry]\nIcon=./\n",
    "[Other]\nIcon=./cover.png\n"])
def test_folder_without_image_file(tmp_path, text):
    (tmp_path / "cover.png").touch()
    _write(tmp_path, text)
    assert folder_image_path(str(tmp_path)) is None


def test_folder_without_directory_file(tmp_path):
    assert folder_image_path(str(tmp_path)) is None


class _Window(QWidget):
    def __init__(self):
        super().__init__()
        self.current_thumb_size = 160
        self._current_thumb_tier = 128
        self.pool = QThreadPool()
        self.thread_pool_manager = SimpleNamespace(get_pool=lambda: self.pool)
        self.thumbnail_view = QListView(self)


def _paint(delegate, folder, item_type="directory"):
    """Paint the folder and return the color at the center of its image."""
    model = QStandardItemModel()
    item = QStandardItem("folder")
    item.setData(item_type, ITEM_TYPE_ROLE)
    item.setData(str(folder), PATH_ROLE)
    item.setData(1.5, MTIME_ROLE)
    model.appendRow(item)
    target = QImage(170, 260, QImage.Format_ARGB32)
    target.fill(0)
    painter = QPainter(target)
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, 170, 260)
    try:
        delegate.paint(painter, option, model.index(0, 0))
    finally:
        painter.end()
    return target.pixelColor(85, 85)


def _finish(window):
    assert window.pool.waitForDone(5000)
    QApplication.processEvents()


def test_delegate_draws_the_image_and_reads_it_again_when_cleared(tmp_path):
    QApplication.instance() or QApplication([])
    QPixmapCache.clear()
    image = QImage(400, 200, QImage.Format_RGB32)
    image.fill(QColor("#ff0000"))
    assert image.save(str(tmp_path / "cover.png"))
    _write(tmp_path, "[Desktop Entry]\nIcon=./cover.png\n")
    window = _Window()
    delegate = app.ThumbnailDelegate(window)
    red = QColor("#ff0000")

    assert _paint(delegate, tmp_path) != red
    _finish(window)
    assert _paint(delegate, tmp_path) == red
    assert not delegate._folder_images_pending

    # Another size: the previous image is drawn until the new one is read.
    window._current_thumb_tier = 256
    assert _paint(delegate, tmp_path) == red
    _finish(window)

    # The parent directory keeps its arrow.
    assert _paint(delegate, tmp_path, "parent_directory") != red

    (tmp_path / "cover.png").unlink()
    delegate.clear_folder_images()
    _paint(delegate, tmp_path)
    _finish(window)
    assert _paint(delegate, tmp_path) != red
    # Known to have no image: not asked again in each paint.
    assert not delegate._folder_images_pending
    # The image of the other size was forgotten too.
    window._current_thumb_tier = 128
    assert _paint(delegate, tmp_path) != red
