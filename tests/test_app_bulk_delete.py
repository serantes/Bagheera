"""Deleting several selected images is done in one batch."""
import os
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QModelIndex
from PySide6.QtWidgets import QApplication

from bagheeraview.core import app, filesystemwatcher, imagescanner, metadatamanager
from bagheeraview.core.constants import PATH_ROLE


@pytest.fixture
def window(tmp_path, monkeypatch):
    qapp = QApplication.instance() or QApplication([])
    monkeypatch.setattr(app, "CONFIG_PATH", str(tmp_path / "config"))
    monkeypatch.setattr(app, "HISTORY_PATH", str(tmp_path / "history"))
    monkeypatch.setattr(app, "BOOKMARKS_PATH", str(tmp_path / "bookmarks"))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback", lambda _: None)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    cache = imagescanner.ThumbnailCache()
    win = app.MainWindow(cache, [], imagescanner.ThreadPoolManager(), None)
    try:
        yield win
    finally:
        win.perform_shutdown()
        win.deleteLater()
        qapp.processEvents()


def _load(win, paths):
    win.found_items_data = [(p, None, 1000.0 + i, [], 0, i + 1, 1)
                            for i, p in enumerate(paths)]
    win._known_paths = set(paths)
    win.rebuild_view(full_reset=True)


def test_trashing_several_images_uses_one_gio_call(window, tmp_path, monkeypatch):
    paths = []
    for name in "abcdef":
        path = tmp_path / f"{name}.jpg"
        path.touch()
        paths.append(str(path))
    _load(window, paths)
    doomed = [paths[1], paths[2], paths[4]]
    monkeypatch.setattr(window, "get_selected_paths", lambda: list(doomed))
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        for target in cmd[3:]:
            os.remove(target)
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(app.subprocess, "run", fake_run)
    removed = []
    window.thumbnail_model.rowsRemoved.connect(
        lambda _parent, first, last: removed.append((first, last)))

    window.delete_current_image(permanent=False)

    assert calls == [["gio", "trash", "--", *doomed]]
    assert removed == [(4, 4), (1, 2)]
    remaining = [paths[0], paths[3], paths[5]]
    assert [item[0] for item in window.found_items_data] == remaining
    assert window._known_paths == set(remaining)
    for path in remaining:
        index = window._path_to_model_index[path]
        assert window.thumbnail_model.data(QModelIndex(index), PATH_ROLE) == path
    assert not set(doomed) & set(window._path_to_model_index)


def test_failed_trash_keeps_the_file_and_reports_once(window, tmp_path, monkeypatch):
    paths = [str(tmp_path / f"{name}.jpg") for name in "ab"]
    for path in paths:
        open(path, "w").close()
    _load(window, paths)
    monkeypatch.setattr(window, "get_selected_paths", lambda: list(paths))

    def fake_run(cmd, **_kwargs):
        os.remove(paths[0])
        return SimpleNamespace(returncode=1, stderr="b.jpg: permission denied")

    monkeypatch.setattr(app.subprocess, "run", fake_run)
    errors = []
    monkeypatch.setattr(app.QMessageBox, "critical",
                        lambda _parent, _title, text: errors.append(text))

    window.delete_current_image(permanent=False)

    assert [item[0] for item in window.found_items_data] == [paths[1]]
    assert len(errors) == 1 and "permission denied" in errors[0]
