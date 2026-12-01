"""Library folders: one whitelist/blacklist rule for every feature."""
import os
import random

import pytest
from PySide6.QtWidgets import QApplication

from bagheeraview.core.app import MainWindow
from bagheeraview.core.constants import APP_CONFIG, IMAGE_EXTENSIONS
from bagheeraview.core.faiss_worker import FAISSSimilarSearchWorker
from bagheeraview.core.imagelibrary import (
    is_path_allowed, iter_library_images, library_settings, parse_folder_list)
from bagheeraview.core.settings import DuplicateFileCounter


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


def test_parse_folder_list():
    assert parse_folder_list("") == ()
    assert parse_folder_list(None) == ()
    assert parse_folder_list(" /a , ~/b,/a/,, ") == (
        "/a", os.path.expanduser("~/b"))
    assert parse_folder_list(["/a", " /b "]) == ("/a", "/b")


def test_library_settings():
    config = {"duplicate_whitelist": "/a,/b", "duplicate_blacklist": "/a/x",
              "scan_hidden_dirs": True}
    assert library_settings(config) == (("/a", "/b"), ("/a/x",), True, False)


def test_the_closest_entry_decides():
    whitelist, blacklist = ["/p", "/p/x/keep"], ["/p/x", "/p/x/keep/no"]
    assert is_path_allowed("/p/a.jpg", whitelist, blacklist)
    assert not is_path_allowed("/p/x/a.jpg", whitelist, blacklist)
    assert is_path_allowed("/p/x/keep/a.jpg", whitelist, blacklist)
    assert not is_path_allowed("/p/x/keep/no/a.jpg", whitelist, blacklist)
    assert not is_path_allowed("/other/a.jpg", whitelist, blacklist)
    # "/p/xy" is not inside "/p/x".
    assert is_path_allowed("/p/xy/a.jpg", whitelist, blacklist)
    # An entry in both lists counts as blacklisted.
    assert not is_path_allowed("/p/a.jpg", ["/p"], ["/p"])


def _make(root, names):
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")


def _names(paths, root):
    return sorted(os.path.relpath(path, root) for path in paths)


def test_iter_library_images(tmp_path):
    _make(tmp_path, ["a.jpg", "notes.txt", ".hidden.jpg", "sub/b.png",
                     ".private/c.jpg", "skip/d.jpg", "skip/keep/e.jpg",
                     "skip/keep/no/f.jpg"])
    root = str(tmp_path)
    skip = str(tmp_path / "skip")

    # Blacklisted folder inside a whitelisted one; overlapping entries list
    # each image once.
    settings = ((root, str(tmp_path / "sub")), (skip,), False, False)
    assert _names(iter_library_images(settings), root) == ["a.jpg", "sub/b.png"]

    # Hidden files and folders follow the scanner settings.
    settings = ((root,), (skip,), True, True)
    assert _names(iter_library_images(settings), root) == [
        ".hidden.jpg", ".private/c.jpg", "a.jpg", "sub/b.png"]

    # A whitelisted folder inside a blacklisted one is included, and a
    # blacklisted folder inside it is excluded again.
    settings = ((root, str(tmp_path / "skip/keep")),
                (skip, str(tmp_path / "skip/keep/no")), False, False)
    assert _names(iter_library_images(settings), root) == [
        "a.jpg", "skip/keep/e.jpg", "sub/b.png"]

    # Image files can be whitelisted, even inside a blacklisted folder.
    settings = ((str(tmp_path / "skip/d.jpg"),), (skip,), False, False)
    assert _names(iter_library_images(settings), root) == ["skip/d.jpg"]

    # An entry in both lists is excluded; deeper whitelisted entries are not.
    settings = ((skip, str(tmp_path / "skip/keep")), (skip,), False, False)
    assert _names(iter_library_images(settings), root) == [
        "skip/keep/e.jpg", "skip/keep/no/f.jpg"]


def test_iter_library_images_matches_the_rule(tmp_path):
    """The walk gives the images is_path_allowed accepts, for random lists."""
    folders = ["a", "a/b", "a/b/c", "a/d", "e", "e/f", "e/f/g"]
    _make(tmp_path, [f"{folder}/{index}.jpg" for folder in folders
                     for index in range(2)])
    every_image = [os.path.join(dirpath, name)
                   for dirpath, _dirs, files in os.walk(tmp_path)
                   for name in files]
    entries = [str(tmp_path / folder) for folder in folders] + [
        str(tmp_path / "a/b/0.jpg"), str(tmp_path / "e/f/g/1.jpg")]
    rng = random.Random(1234)
    for _attempt in range(200):
        whitelist = rng.sample(entries, rng.randint(1, 4))
        blacklist = rng.sample(entries, rng.randint(0, 4))
        walked = list(iter_library_images(
            (whitelist, blacklist, False, False)))
        assert len(walked) == len(set(walked))
        expected = {path for path in every_image
                    if is_path_allowed(path, whitelist, blacklist)}
        assert set(walked) == expected, (whitelist, blacklist)


def test_every_feature_lists_the_same_images(qapp, tmp_path, monkeypatch):
    _make(tmp_path, ["a.jpg", "sub/b.jpg", "skip/d.jpg", "skip/keep/e.jpg"])
    whitelist = [str(tmp_path), str(tmp_path / "sub"),
                 str(tmp_path / "skip/keep")]
    blacklist = [str(tmp_path / "skip")]
    monkeypatch.setitem(APP_CONFIG, "duplicate_whitelist", ",".join(whitelist))
    monkeypatch.setitem(APP_CONFIG, "duplicate_blacklist", ",".join(blacklist))
    monkeypatch.setitem(APP_CONFIG, "scan_hidden_dirs", False)
    monkeypatch.setitem(APP_CONFIG, "scan_hidden_files", False)
    expected = ["a.jpg", "skip/keep/e.jpg", "sub/b.jpg"]
    root = str(tmp_path)

    # Duplicate detection and batch region detection.
    assert _names(MainWindow._gather_files_for_duplicates(None), root) == \
        expected
    # Image count of the settings dialog.
    counter = DuplicateFileCounter(whitelist, set(blacklist),
                                   IMAGE_EXTENSIONS)
    counts = []
    counter.finished.connect(counts.append)
    counter.run()
    assert counts == [len(expected)]
    # Similar image search.
    worker = FAISSSimilarSearchWorker(
        str(tmp_path / "a.jpg"), 80, ",".join(whitelist), ",".join(blacklist))
    assert _names(worker._get_all_images(), root) == expected
    # Region browser (all the images).
    assert _names(iter_library_images(library_settings()), root) == expected
