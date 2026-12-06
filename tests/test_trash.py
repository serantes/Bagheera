"""Tests for restoring files from the freedesktop.org trash."""
import os

import pytest

from bagheeraview.core import trash


def _trash(trash_dir, path, name, date, stored_path=None):
    """Moves a file into a fake trash directory the way gio does."""
    os.makedirs(os.path.join(trash_dir, "files"), exist_ok=True)
    os.makedirs(os.path.join(trash_dir, "info"), exist_ok=True)
    os.rename(path, os.path.join(trash_dir, "files", name))
    quoted = (stored_path or path).replace(" ", "%20")
    with open(os.path.join(trash_dir, "info", name + ".trashinfo"), "w",
              encoding="utf-8") as info:
        info.write(f"[Trash Info]\nPath={quoted}\nDeletionDate={date}\n")


@pytest.fixture()
def home_trash(tmp_path, monkeypatch):
    data_home = tmp_path / "data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data_home))
    # Only the home trash: never look at the real mount of tmp_path.
    monkeypatch.setattr(trash, "_candidate_trash_dirs",
                        lambda path: [(str(data_home / "Trash"), None)])
    return str(data_home / "Trash")


def test_restores_the_last_trashed_copy(tmp_path, home_trash):
    photo = tmp_path / "pics" / "my photo.png"
    photo.parent.mkdir()
    for content, name, date in (("old", "my photo.png", "2026-12-01T10:00:00"),
                                ("new", "my photo.2.png", "2026-12-02T10:00:00")):
        photo.write_text(content)
        _trash(home_trash, str(photo), name, date)

    trash.restore_from_trash(str(photo))

    assert photo.read_text() == "new"
    assert not os.path.exists(
        os.path.join(home_trash, "info", "my photo.2.png.trashinfo"))
    # The older copy stays in the trash and can be restored next.
    photo.unlink()
    trash.restore_from_trash(str(photo))
    assert photo.read_text() == "old"


def test_recreates_the_missing_folder(tmp_path, home_trash):
    photo = tmp_path / "gone" / "a.png"
    photo.parent.mkdir()
    photo.write_text("x")
    _trash(home_trash, str(photo), "a.png", "2026-12-01T10:00:00")
    photo.parent.rmdir()

    trash.restore_from_trash(str(photo))

    assert photo.read_text() == "x"


def test_never_overwrites_an_existing_file(tmp_path, home_trash):
    photo = tmp_path / "a.png"
    photo.write_text("trashed")
    _trash(home_trash, str(photo), "a.png", "2026-12-01T10:00:00")
    photo.write_text("new file")

    with pytest.raises(FileExistsError):
        trash.restore_from_trash(str(photo))
    assert photo.read_text() == "new file"


def test_missing_copy_raises(tmp_path, home_trash):
    with pytest.raises(FileNotFoundError):
        trash.restore_from_trash(str(tmp_path / "a.png"))


def test_mount_trash_stores_relative_paths(tmp_path, monkeypatch):
    top = tmp_path / "mnt"
    trash_dir = str(top / ".Trash-1000")
    photo = top / "pics" / "a.png"
    photo.parent.mkdir(parents=True)
    photo.write_text("x")
    _trash(trash_dir, str(photo), "a.png", "2026-12-01T10:00:00",
           stored_path="pics/a.png")
    monkeypatch.setattr(trash, "_candidate_trash_dirs",
                        lambda path: [(str(tmp_path / "none"), None),
                                      (trash_dir, str(top))])

    trash.restore_from_trash(str(photo))

    assert photo.read_text() == "x"


def test_main_window_queues_the_restored_file(tmp_path, home_trash):
    """The restored file is added like a new one, even if the watcher is
    still ignoring its path."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from bagheeraview.core.app import MainWindow

    photo = tmp_path / "a.png"
    photo.write_text("x")
    _trash(home_trash, str(photo), "a.png", "2026-12-01T10:00:00")
    window = SimpleNamespace(_mark_path_as_app_modified=MagicMock(),
                             _fs_created_queue=set(),
                             _fs_created_timer=MagicMock())

    MainWindow.restore_trashed_file(window, str(photo))

    assert photo.exists()
    assert window._fs_created_queue == {str(photo)}
    window._fs_created_timer.start.assert_called_once()


def _overwrite_window():
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from bagheeraview.core.app import MainWindow

    window = SimpleNamespace(_mark_path_as_app_modified=MagicMock(),
                             _fs_created_queue=set(),
                             _fs_created_timer=MagicMock(),
                             propagate_rename=MagicMock(),
                             _forget_path=MagicMock())
    window.restore_trashed_file = \
        lambda path: MainWindow.restore_trashed_file(window, path)
    return MainWindow, window


@pytest.mark.parametrize("final_name", ["b.png", "b.jpg"])
def test_undo_overwrite_after_rename(tmp_path, home_trash, final_name):
    main_window, window = _overwrite_window()
    source, target = tmp_path / "a.jpg", tmp_path / "b.png"
    final = tmp_path / final_name
    target.write_text("replaced")
    _trash(home_trash, str(target), "b.png", "2026-12-01T10:00:00")
    final.write_text("kept")

    main_window.undo_overwrite(window, str(source), str(target), str(final),
                               "renamed")

    assert source.read_text() == "kept"
    assert target.read_text() == "replaced"
    if final != target:
        assert not final.exists()
    window.propagate_rename.assert_called_once_with(str(final), str(source))


def test_undo_overwrite_after_copy_removes_the_copy(tmp_path, home_trash):
    main_window, window = _overwrite_window()
    source, target = tmp_path / "a.png", tmp_path / "b.png"
    target.write_text("replaced")
    _trash(home_trash, str(target), "b.png", "2026-12-01T10:00:00")
    source.write_text("kept")
    target.write_text("kept")  # The copy.

    main_window.undo_overwrite(window, str(source), str(target), str(target),
                               "copied")

    assert source.read_text() == "kept"
    assert target.read_text() == "replaced"
    window._forget_path.assert_called_once_with(str(target))


def test_undo_overwrite_changes_nothing_without_trashed_copy(tmp_path,
                                                             home_trash):
    main_window, window = _overwrite_window()
    source, target = tmp_path / "a.png", tmp_path / "b.png"
    target.write_text("kept")
    with pytest.raises(FileNotFoundError):
        main_window.undo_overwrite(window, str(source), str(target),
                                   str(target), "renamed")
    assert target.read_text() == "kept" and not source.exists()
