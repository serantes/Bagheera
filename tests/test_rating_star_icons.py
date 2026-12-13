"""The rating stars must be visible whatever the icon theme has."""
import pytest
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication

from bagheeraview.core import widgets

NAMES = ("rating_full", "rating_half", "rating_empty")


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def use_theme(monkeypatch, theme_names):
    """Pretend that the icon theme only has these names, all plain blue."""
    def from_theme(name):
        if name not in theme_names:
            return QIcon()
        pixmap = QPixmap(32, 32)
        pixmap.fill("blue")
        return QIcon(pixmap)

    class ThemeIcon(QIcon):
        hasThemeIcon = staticmethod(lambda name: name in theme_names)
        fromTheme = staticmethod(from_theme)

    monkeypatch.setattr(widgets, "QIcon", ThemeIcon)


def center_colors(icons):
    """The colors at both sides of the center of each icon."""
    images = [icon.pixmap(32, 32).toImage() for icon in icons]
    assert not any(image.isNull() for image in images)
    return [(image.pixelColor(image.width() * 3 // 8, image.height() // 2).name(),
             image.pixelColor(image.width() * 5 // 8, image.height() // 2).name())
            for image in images]


@pytest.mark.parametrize("theme_names", [(), NAMES[:1]])
def test_own_stars_are_used_unless_the_theme_has_all(qapp, monkeypatch, theme_names):
    use_theme(monkeypatch, theme_names)
    full, half, empty = center_colors(widgets.rating_star_icons())
    assert full[0] == full[1] == half[0]
    assert empty[0] == empty[1] == half[1]
    assert full != empty
    assert "#0000ff" not in full + half + empty


def test_stars_of_the_theme_are_preferred(qapp, monkeypatch):
    use_theme(monkeypatch, NAMES)
    assert center_colors(widgets.rating_star_icons()) == [("#0000ff", "#0000ff")] * 3


def test_every_star_of_the_widget_is_drawn(qapp, monkeypatch):
    use_theme(monkeypatch, ())
    widget = widgets.RatingWidget()
    widget._current_rating = 5
    widget.update_stars()
    for star in widget.stars:
        image = star.pixmap().toImage()
        assert image.pixelColor(image.width() // 2, image.height() // 2).alpha() > 0
