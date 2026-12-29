"""The ignored pairs of an image sent to the trash that comes back.

The window where it was deleted decides. Those that review pairs keep them.
The thumbnails do not, so the image is compared again as a new one.
"""
import os
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtWidgets import QMessageBox

pytest.importorskip("imagehash")

from bagheeraview.core import app, constants, trash  # noqa: E402
from bagheeraview.core.comparedialog import ImageCompareDialog  # noqa: E402
from bagheeraview.core.duplicatecache import HashesMaintenance  # noqa: E402
from bagheeraview.core.duplicatedialog import (  # noqa: E402
    DuplicateManagerDialog)
from test_linked_images import (  # noqa: E402, F401 - fixtures
    _detect, _load, _stored, cache, window)
from test_trash import _trash, home_trash  # noqa: E402, F401 - fixture

# flake8: noqa: F811

WINDOWS = pytest.mark.parametrize("kind", ["duplicates", "ignored", "compared"])


@pytest.fixture
def paths(tmp_path, window, cache, home_trash, monkeypatch):
    """Three sizes of a picture. The pair of the first two is ignored."""
    def run(command, **_kwargs):
        for path in command[command.index("trash") + 1:]:
            if path != "--":
                _trash(home_trash, path, os.path.basename(path),
                       "2026-12-01T10:00:00")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(app.subprocess, "run", run)
    monkeypatch.setitem(constants.APP_CONFIG, "duplicate_confirm_delete", False)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    result = []
    for name, size in (("a.png", 100), ("b.png", 120), ("c.png", 140)):
        result.append(str(tmp_path / name))
        Image.radial_gradient("L").resize((size, size)).save(result[-1])
    _load(window, *result)
    assert len(_detect(cache, *result)) == 3
    cache.mark_as_exception(*result[:2], similarity=100, timestamp=1000)
    cache.mark_as_pending(*result[:2], False)
    return result


@pytest.fixture
def review(window, cache, paths):
    """Return a function that opens one of the windows that review pairs."""
    dialogs = []

    def _open(kind):
        if kind == "compared":
            dialog = ImageCompareDialog(paths[0], paths[2], cache, window)
        elif kind == "ignored":
            dialog = DuplicateManagerDialog(
                cache.get_all_exceptions(), cache, window, review_mode=True)
        else:
            pairs = [pair._replace(path1=str(pair.path1), path2=str(pair.path2))
                     for pair in cache.get_all_pending_duplicates(paths)]
            dialog = DuplicateManagerDialog(pairs, cache, window)
        dialogs.append(dialog)
        return dialog

    yield _open
    for dialog in dialogs:
        dialog.close()


def _overwrite_first(dialog, first):
    """Replace the first image with the one it is compared with."""
    panes = {}
    for row in range(dialog.table_widget.rowCount()):
        dialog.table_widget.setCurrentCell(row, 0)
        panes = {pane.controller.get_current_path(): pane
                 for pane in (dialog.left_pane, dialog.right_pane)}
        if first in panes:
            break
    del panes[first]
    dialog.active_pane, = panes.values()
    dialog._overwrite_selected()


@WINDOWS
@pytest.mark.parametrize("how", ["undo", "desktop"])
def test_an_image_comes_back_with_its_ignored_pairs(
        cache, paths, review, kind, how):
    first, second, third = paths
    dialog = review(kind)
    listed = list(dialog.duplicates)

    dialog._handle_action(delete_path=first, permanent=False)
    assert not os.path.exists(first)
    if how == "undo":
        dialog._undo_last_action()
        assert dialog.duplicates == listed
    else:
        trash.restore_from_trash(first)

    assert os.path.exists(first)
    assert _stored(cache, ignored=True) == {frozenset((first, second))}
    assert frozenset((first, second)) not in _stored(cache, ignored=False)
    assert _detect(cache, *paths) == {
        frozenset((first, third)), frozenset((second, third))}


@WINDOWS
def test_undo_an_overwrite_with_the_ignored_pairs(cache, paths, review, kind):
    ignored = {frozenset(paths[:2])}
    contents = [open(path, "rb").read() for path in paths]
    dialog = review(kind)

    _overwrite_first(dialog, paths[0])
    assert [open(path, "rb").read() for path in paths
            if os.path.exists(path)] != contents
    assert _stored(cache, ignored=True) == set()
    dialog._undo_last_action()

    assert [open(path, "rb").read() for path in paths] == contents
    assert _stored(cache, ignored=True) == ignored
    assert not ignored & _stored(cache, ignored=False)
    assert not ignored & _detect(cache, *paths)


@WINDOWS
def test_an_image_whose_overwrite_failed_keeps_its_ignored_pairs(
        cache, paths, review, kind, monkeypatch):
    def fail(*_args, **_kwargs):
        raise OSError("read-only")

    messages = []
    monkeypatch.setattr(QMessageBox, "critical",
                        lambda *args: messages.append(args[-1]))
    dialog = review(kind)
    with monkeypatch.context() as patched:
        patched.setattr(app.os, "replace", fail)
        patched.setattr(app.shutil, "copy2", fail)
        _overwrite_first(dialog, paths[0])
    assert messages and not os.path.exists(paths[0])

    trash.restore_from_trash(paths[0])

    assert _stored(cache, ignored=True) == {frozenset(paths[:2])}
    assert frozenset(paths[:2]) not in _stored(cache, ignored=False)


def test_undo_when_the_maintenance_has_removed_the_pairs(cache, paths, review):
    dialog = review("duplicates")
    dialog._handle_action(delete_path=paths[0], permanent=False)
    HashesMaintenance(cache).run()
    assert _stored(cache, ignored=True) == set()

    dialog._undo_last_action()

    assert _stored(cache, ignored=True) == {frozenset(paths[:2])}


def test_undo_when_the_other_image_was_renamed(window, cache, paths, review):
    first, second, _third = paths
    dialog = review("duplicates")
    dialog._handle_action(delete_path=first, permanent=False)
    renamed = second.replace("b.png", "renamed.png")
    os.rename(second, renamed)
    window.propagate_rename(second, renamed)

    dialog._undo_last_action()

    assert _stored(cache, ignored=True) == {frozenset((first, renamed))}


@WINDOWS
def test_a_permanent_deletion_forgets_the_pairs(cache, paths, review, kind):
    review(kind)._handle_action(delete_path=paths[0], permanent=True)

    assert not os.path.exists(paths[0])
    assert _stored(cache, ignored=True) == set()


@pytest.mark.parametrize("how", ["selection", "similar images"])
def test_an_image_deleted_from_the_thumbnails_is_compared_again(
        window, cache, paths, how):
    first, second, _third = paths
    if how == "selection":
        window.delete_current_image(permanent=False, paths=[first])
    else:
        window.delete_file_by_path(first, permanent=False)
    assert not os.path.exists(first)
    assert _stored(cache, ignored=True) == set()

    trash.restore_from_trash(first)

    assert frozenset((first, second)) in _detect(cache, *paths)
