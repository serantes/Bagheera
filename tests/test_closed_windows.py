"""What is closed or replaced in the viewer does not stay in memory."""
import json
from unittest.mock import Mock

import pytest
import shiboken6
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from bagheeraview.core import app, similardialog
from bagheeraview.core.duplicatecache import DuplicateCache, DuplicateResult
from test_viewer_target import activate, load, paths, window  # noqa: F401 - fixtures

# The fixtures of the other file are imported, and each test takes them.
# flake8: noqa: F811


@pytest.fixture(autouse=True)
def _without_threads(monkeypatch):
    """Look for no images, neither in the folders nor for the similar ones."""
    monkeypatch.setattr(app.MainWindow, "start_scan", lambda *_args, **_kwargs: None)

    def worker(*_args, **_kwargs):
        result = Mock()
        result.isRunning.return_value = False
        return result

    monkeypatch.setattr(similardialog, "FAISSSimilarSearchWorker", worker)


def settle():
    """Attend to what is pending, also to destroy the objects.

    Outside an event loop, processEvents() does not destroy them.
    """
    for _turn in range(3):
        QApplication.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


# --- Viewers ---

def _open_thumbnail(window, paths):
    window.open_viewer_for_paths(paths, 2)


def _open_searched_file(window, paths):
    window.process_term(f"file:/{paths[2]}")


def _open_argument(window, paths):
    window.handle_initial_args([paths[2]])


def _open_layout(window, paths):
    layout = f"{paths[0]}.layout"
    with open(layout, "w", encoding="utf-8") as file:
        json.dump({"viewers": [{"path": paths[2]}]}, file)
    window.restore_layout(layout)


@pytest.mark.parametrize("open_viewer", (
    _open_thumbnail, _open_searched_file, _open_argument, _open_layout))
def test_a_closed_viewer_is_forgotten(window, paths, open_viewer):
    """The list of the window made each one stay, with its images."""
    open_viewer(window, paths)
    settle()
    viewer, = window.viewers
    assert viewer.controller.get_current_path() == paths[2]
    window.open_viewer_for_paths(paths, 4)
    other = window.viewers[-1]

    viewer.close()
    settle()
    assert not shiboken6.isValid(viewer)
    assert window.viewers == [other]


# --- Thumbnails ---

def test_the_thumbnails_of_the_previous_search_are_freed(window, paths):
    replaced = [window.thumbnail_model, window.proxy_model, window.delegate]
    window._set_thumbnail_model()
    settle()
    assert not any(map(shiboken6.isValid, replaced))

    # The new ones work.
    load(window, paths[:4])
    assert window.proxy_model.get_visible_paths() == paths[:4]
    assert window.thumbnail_view.model() is window.proxy_model
    assert window.thumbnail_view.itemDelegate() is window.delegate
    assert not window.grab().isNull()


# --- Dialogs ---

def _pair(paths):
    return [DuplicateResult(paths[0], paths[1], "hash", False, 90, 0)]


def _open_duplicates(window, paths):
    window.on_duplicates_found(_pair(paths))


def _open_ignored(window, paths):
    window._show_ignored_duplicates(_pair(paths))


def _open_similar(window, paths):
    window.find_similar_images(paths[0])


def _open_comparison(window, paths):
    window.compare_images(paths[0], paths[1])


@pytest.mark.parametrize("way", ("button", "Escape"))
@pytest.mark.parametrize("open_dialog", (
    _open_duplicates, _open_ignored, _open_similar, _open_comparison))
def test_a_closed_dialog_is_freed(window, paths, open_dialog, way):
    window.duplicate_cache = DuplicateCache()
    before = set(QApplication.topLevelWidgets())
    open_dialog(window, paths)
    dialog, = [
        widget for widget in QApplication.topLevelWidgets()
        if isinstance(widget, QDialog) and widget not in before]
    activate(dialog)

    if way == "Escape":
        QTest.keyClick(dialog, Qt.Key_Escape)
    else:
        dialog.close()
    settle()
    assert not shiboken6.isValid(dialog)


@pytest.mark.parametrize("answer", (QDialog.Rejected, QDialog.Accepted))
def test_the_settings_dialog_is_freed(window, monkeypatch, answer):
    shown = []

    def run(dialog):
        shown.append(dialog)
        dialog.done(answer)
        return answer

    monkeypatch.setattr(app.SettingsDialog, "exec", run)
    window.show_settings_dialog()
    settle()
    dialog, = shown
    assert not shiboken6.isValid(dialog)
