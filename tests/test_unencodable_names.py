"""Images whose names are not UTF-8: the databases cannot hold their paths."""
import logging
import os
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QThreadPool

from bagheeraview.core import app, faiss_worker, filesystemwatcher
from bagheeraview.core.constants import APP_CONFIG
from bagheeraview.core.duplicatecache import DuplicateDetector
from bagheeraview.core.imagelibrary import library_settings
from bagheeraview.core.imagescanner import ImageScanner
from test_duplicate_integration import _make_cache
from test_embedding_refresh import images, vectors  # noqa: F401 - fixtures
from test_external_changes import _wait, watched, window  # noqa: F401 - fixtures

NAME = b"ma\xf1ana.png"  # In ISO 8859-1.


def _unencodable(folder, name=NAME):
    path = os.path.join(str(folder), os.fsdecode(name))
    with pytest.raises(UnicodeEncodeError):
        path.encode()
    return path


def _picture(path, seed):
    """Save an image of noise, the same one for the same seed."""
    pixels = np.random.default_rng(seed).integers(0, 255, (8, 8, 3), np.uint8)
    Image.fromarray(pixels).resize((64, 64)).save(path, format="PNG")
    return str(path)


@pytest.fixture
def detect(tmp_path, monkeypatch):
    """Return a function that looks for the duplicates of some paths.

    It returns the names of each pair found.
    """
    monkeypatch.setattr(faiss_worker, "DB_PATH", str(tmp_path / "vectors.db"))
    cache, pool = _make_cache(tmp_path), QThreadPool()

    def run(paths, **options):
        found, errors, finished = [], [], []
        detector = DuplicateDetector(
            paths, cache, SimpleNamespace(get_pool=lambda: pool), **options)
        detector.duplicates_found.connect(found.append)
        detector.detection_failed.connect(errors.append)
        detector.detection_finished.connect(lambda: finished.append(True))
        detector.run()
        assert (errors, finished) == ([], [True])
        return [sorted(map(os.path.basename, pair[:2])) for pair in found[-1]]

    yield run
    pool.waitForDone()
    cache.lmdb_close()


@pytest.mark.parametrize("library", (False, True))
def test_the_other_duplicates_are_found(
        detect, tmp_path, monkeypatch, caplog, library):
    """One of these names made the whole detection fail."""
    folder = tmp_path / "photos"
    folder.mkdir()
    paths = [_picture(folder / "a.png", 1), _picture(folder / "b.png", 1),
             _picture(folder / "c.png", 2), _picture(_unencodable(folder), 1)]
    options = {}
    if library:
        monkeypatch.setitem(APP_CONFIG, "library", {"whitelist": [str(folder)]})
        options["library"] = library_settings()
        paths = []

    for _time in range(2):  # Also when it reads what it saved.
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            assert detect(paths, **options) == [["a.png", "b.png"]]
        assert "1 images are left out, as their names are not UTF-8" in caplog.text


def test_a_folder_with_only_such_names_has_no_duplicates(detect, tmp_path):
    assert detect([_picture(_unencodable(tmp_path), 1),
                   _picture(_unencodable(tmp_path, b"\xe1rbol.png"), 1)]) == []


def test_the_artificial_intelligence_leaves_them_out(detect, images):  # noqa: F811
    """The first two images are alike for it, and the other one is not."""
    paths, analyzed = images
    unencodable = _unencodable(os.path.dirname(paths[0]))
    os.link(paths[0], unencodable + ".1.jpg")
    # They are not images: only their vectors are alike.
    assert detect([*paths, unencodable + ".1.jpg"], ai_enabled=True) == [
        ["1.jpg", "2.jpg"]]
    assert analyzed == [["1.jpg", "2.jpg", "3.jpg"]]


def _similar(target, visible_paths=None, whitelist=""):
    worker = faiss_worker.FAISSSimilarSearchWorker(
        target, 90, whitelist, "", visible_paths=visible_paths)
    results, errors = [], []
    worker.results_found.connect(results.append)
    worker.error.connect(errors.append)
    worker.run()
    assert errors == []
    found, = results
    return [os.path.basename(path) for path, _similarity in found]


@pytest.mark.parametrize("library", (False, True))
def test_similar_images_are_searched_for_without_them(images, library):  # noqa: F811
    paths, analyzed = images
    unencodable = _unencodable(os.path.dirname(paths[0]), b"\xf1.jpg")
    os.link(paths[0], unencodable)
    if library:
        assert _similar(
            paths[0], whitelist=os.path.dirname(paths[0])) == ["2.jpg"]
    else:
        assert _similar(paths[0], [*paths, unencodable]) == ["2.jpg"]
    assert not any("\udcf1" in name for names in analyzed for name in names)


def test_images_similar_to_one_of_them_are_searched_for(
        images, monkeypatch):  # noqa: F811
    """Its vector is calculated each time: it cannot be saved."""
    paths, _analyzed = images
    unencodable = _unencodable(os.path.dirname(paths[0]), b"\xf1.jpg")
    os.link(paths[2], unencodable)
    embedded = []

    def embed(path, *_args, **_kwargs):
        embedded.append(path)
        vector = np.zeros(faiss_worker._EMBEDDING_DIM, dtype=np.float32)
        vector[ord("y")] = 1
        return vector

    monkeypatch.setattr(faiss_worker, "_embed_single_image", embed)
    assert _similar(unencodable, [*paths, unencodable]) == ["3.jpg"]
    assert embedded == [unencodable]


@pytest.fixture
def folder(tmp_path):
    """A folder with an image, a subfolder, and names that are not UTF-8."""
    path = tmp_path / "album"
    for name in (b"a.png", NAME, b"one/b.png", b"one/" + NAME,
                 b"ma\xf1ana/c.png"):
        file = os.path.join(os.fsencode(path), name)
        os.makedirs(os.path.dirname(file), exist_ok=True)
        _picture(os.fsdecode(file), 1)
    return str(path)


@pytest.mark.parametrize("cached", (False, True))
def test_the_scan_leaves_them_out(folder, cached):
    lists = {}
    cache = SimpleNamespace(
        get_directory_cache=lambda path: lists.get(path, (0, [])),
        set_directory_cache=lambda path, *data: lists.update({path: data}))
    for _time in range(1 + cached):
        scanner = ImageScanner(cache, [folder], scan_max_level=2)
        scanner.scan_files()
    assert sorted(scanner.all_files) == [
        f"{folder}/a.png", f"{folder}/one/b.png"]
    # The images of a folder that is not read are not counted.
    assert scanner.unshown_paths == {
        _unencodable(folder), _unencodable(f"{folder}/one"),
        _unencodable(folder, b"ma\xf1ana")}


def test_the_scan_of_a_folder_without_its_subfolders_leaves_them_out(folder):
    scanner = ImageScanner(None, [folder], directory_navigation=True)
    folders = []
    scanner.directories_found.connect(lambda _root, found: folders.extend(found))
    scanner._scan_navigation_directory()
    assert scanner.all_files == [f"{folder}/a.png"]
    assert folders == [f"{folder}/one"]
    assert scanner.unshown_paths == {
        _unencodable(folder), _unencodable(folder, b"ma\xf1ana")}


@pytest.mark.parametrize("is_file_list", (False, True))
def test_the_scan_of_some_files_leaves_them_out(folder, is_file_list):
    names = [f"{folder}/a.png", _unencodable(folder)]
    scanner = ImageScanner(None, names, is_file_list=is_file_list)
    if not is_file_list:
        scanner.scan_files()
    assert scanner.all_files == names[:1]
    assert scanner.unshown_paths == {names[1]}


@pytest.mark.parametrize("names,text", (
    ([], ""),
    ([NAME], "1 file or folder is not shown: its name is not UTF-8"),
    ([NAME, b"\xe1rbol.png"],
     "2 files or folders are not shown: their names are not UTF-8")))
def test_the_window_tells_how_many_are_left_out(
        window, tmp_path, monkeypatch, caplog, names, text):  # noqa: F811
    monkeypatch.setitem(APP_CONFIG, "scan_max_level", 0)
    album = tmp_path / "album"
    album.mkdir()
    for name in [b"a.png", *names]:
        _picture(os.path.join(str(album), os.fsdecode(name)), 1)
    win, *_images = window
    win.start_scan([str(album)])
    _wait(lambda: not win._is_loading)
    assert win.status_lbl.text() == "Done: 1 images" + (text and f". {text}")
    win.on_high_res_generation_finished()
    assert win.status_lbl.text() == \
        "High-res thumbnails generated." + (text and f" {text}")
    assert [item[0] for item in win.found_items_data] == [f"{album}/a.png"]
    assert ("as their names are not UTF-8" in caplog.text) == bool(names)


def test_the_next_folder_is_not_one_of_them(tmp_path):
    for name in (b"a", b"ma\xf1ana", b"z"):
        os.mkdir(os.path.join(os.fsencode(tmp_path), name))
    assert app._sibling_folder(str(tmp_path / "a"), 1) == str(tmp_path / "z")
    assert app._sibling_folder(str(tmp_path / "z"), -1) == str(tmp_path / "a")


@pytest.mark.skipif(not filesystemwatcher.HAVE_WATCHDOG,
                    reason="watchdog is not installed")
def test_the_watcher_does_not_tell_of_them(watched):  # noqa: F811
    """Qt would change their names into those of files that do not exist."""
    folder, events = watched
    name = _unencodable(folder, b"\xf1.jpg")
    other = _unencodable(folder, b"\xe1.jpg")
    (folder / "c.txt").write_text("text")
    os.rename(folder / "c.txt", other)
    os.remove(other)
    os.rename(folder / "a.jpg", name)
    os.rename(name, other)
    os.rename(other, folder / "d.jpg")
    _wait(lambda: len(events) == 2)
    assert events == [("file_deleted", "a.jpg"), ("file_created", "d.jpg")]
