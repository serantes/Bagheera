import pytest
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication

from bagheeraview.core import widgets, xattrmanager


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def attributes(monkeypatch):
    values = {}

    def get_attribute(path, name, default=""):
        return values.get((path, name), default)

    def set_attribute(path, name, value):
        if value is None:
            values.pop((path, name), None)
        else:
            values[(path, name)] = value

    monkeypatch.setattr(widgets.XattrManager, "get_attribute", get_attribute)
    monkeypatch.setattr(widgets.XattrManager, "set_attribute", set_attribute)
    return values


def test_rating_widget_marks_mixed_values_and_applies_to_all(
        qapp, attributes):
    paths = ["first.jpg", "second.jpg"]
    attributes[(paths[0], widgets.RATING_XATTR_NAME)] = "2"
    attributes[(paths[1], widgets.RATING_XATTR_NAME)] = "4"
    widget = widgets.RatingWidget()

    widget.set_files(paths)

    assert widget._current_rating == 2
    assert widget.rating_label.styleSheet() == "color: #d32f2f;"
    assert not widget.btn_apply.isHidden()

    widget.save_rating()

    assert all(
        attributes[(path, widgets.RATING_XATTR_NAME)] == "2"
        for path in paths)
    assert not widget._mixed_rating
    assert widget.btn_apply.isHidden()


def test_comment_widget_marks_mixed_values_and_applies_to_all(
        qapp, attributes):
    paths = ["first.jpg", "second.jpg"]
    attributes[(paths[0], widgets.XATTR_COMMENT_NAME)] = "first comment"
    attributes[(paths[1], widgets.XATTR_COMMENT_NAME)] = "second comment"
    widget = widgets.CommentWidget()

    widget.set_files(paths)

    assert widget.comment_edit.toPlainText() == "first comment"
    assert "color: #d32f2f" in widget.comment_edit.styleSheet()
    assert not widget.btn_apply.isHidden()

    widget.save_comment()

    assert all(
        attributes[(path, widgets.XATTR_COMMENT_NAME)] == "first comment"
        for path in paths)
    assert not widget._mixed_comment
    assert widget.btn_apply.isHidden()


def test_comment_widget_keeps_what_looks_like_html(qapp, attributes):
    """It was shown with that format, and lost it when it was edited."""
    comment = "<b>Bridge</b> & river\n<i>at night</i>"
    attributes[("first.jpg", widgets.XATTR_COMMENT_NAME)] = comment
    widget = widgets.CommentWidget()

    widget.set_files(["first.jpg"])
    assert widget.comment_edit.toPlainText() == comment
    assert widget.btn_apply.isHidden()

    widget.comment_edit.moveCursor(QTextCursor.End)
    widget.comment_edit.insertPlainText("!")
    widget.save_comment()
    assert attributes[("first.jpg", widgets.XATTR_COMMENT_NAME)] == comment + "!"


def test_attributes_that_are_not_utf8_are_shown(qapp, monkeypatch):
    """Other programs can write anything; the image could not be shown."""
    raw = {
        xattrmanager.XATTR_NAME: b"Place/M\xe1laga,trip",
        widgets.RATING_XATTR_NAME: b"\xff",
        widgets.XATTR_COMMENT_NAME: b"ma\xf1ana",
    }
    monkeypatch.setattr(xattrmanager.os, "getxattr", lambda _path, name: raw[name])

    assert xattrmanager.load_common_metadata("first.jpg") == (
        ["Place/M\N{REPLACEMENT CHARACTER}laga", "trip"], 0)
    comment = widgets.CommentWidget()
    comment.set_files(["first.jpg"])
    assert comment.comment_edit.toPlainText() == "ma\N{REPLACEMENT CHARACTER}ana"
    rating = widgets.RatingWidget()
    rating.set_files(["first.jpg"])
    assert rating._current_rating == 0

    # But the tags are not written with what was not understood.
    monkeypatch.setattr(xattrmanager.os, "setxattr", lambda *_args: pytest.fail())
    with pytest.raises(OSError, match="not readable"):
        xattrmanager.change_file_tags("first.jpg", lambda tags: tags | {"night"})
