"""An image with several names is only deleted with the last of them.

The names are hard links, or symbolic links to the file. The pairs of the
image are stored with one of them, but they go on without it.
"""
import os
import shutil
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtWidgets import QApplication, QMessageBox

pytest.importorskip("imagehash")

from bagheeraview.core import (  # noqa: E402
    app, duplicatecache, filesystemwatcher, imagescanner, metadatamanager)
from bagheeraview.core.deletedfiles import find_names_left  # noqa: E402
from bagheeraview.core.duplicatecache import (  # noqa: E402
    DuplicateCache, DuplicateDetector, HashesMaintenance)
from bagheeraview.core.pairrecords import split_pair  # noqa: E402

LINKS = pytest.mark.parametrize("link", [os.link, os.symlink],
                                ids=["hard", "symbolic"])


def _picture(path, color):
    path.parent.mkdir(exist_ok=True)
    Image.new("RGB", (32, 24), color).save(path)
    return str(path)


def _shown(*paths):
    """Return some files as the thumbnail list knows them."""
    return [(path, os.stat(path).st_dev, os.stat(path).st_ino)
            for path in paths]


# --- The files that remain ---

@pytest.fixture
def image(tmp_path):
    return _picture(tmp_path / "a" / "image.png", "red")


@pytest.fixture
def name(tmp_path):
    """A path in another folder for a second name."""
    (tmp_path / "b").mkdir()
    return str(tmp_path / "b" / "name.png")


def test_an_image_with_one_name_does_not_remain(image, tmp_path):
    copy = _picture(tmp_path / "a" / "copy.png", "red")
    missing = str(tmp_path / "missing.png")
    broken = str(tmp_path / "broken.png")
    os.symlink(missing, broken)

    assert find_names_left([image, missing, broken], _shown(image, copy)) == {}


def test_a_hard_link_leaves_the_other_names(image, name):
    os.link(image, name)

    assert find_names_left([image]) == {image: None}
    assert find_names_left([image], _shown(image, name)) == {image: name}
    assert find_names_left([name], _shown(image, name)) == {name: image}
    assert find_names_left([image, name], _shown(image, name)) == {}


def test_a_symbolic_link_leaves_its_target(image, name):
    os.symlink(image, name)

    assert find_names_left([name]) == {name: image}
    assert find_names_left([image], _shown(image, name)) == {}
    assert find_names_left([image, name], _shown(image, name)) == {}


def test_hard_and_symbolic_links(image, name, tmp_path):
    os.link(image, name)
    symbolic = str(tmp_path / "symbolic.png")
    os.symlink(image, symbolic)
    shown = _shown(name, symbolic)

    # The symbolic link is not another name of a file that lost its target.
    assert find_names_left([image], _shown(symbolic)) == {image: None}
    assert find_names_left([image], shown) == {image: name}
    assert find_names_left([image, symbolic], shown) == {
        image: name, symbolic: name}
    assert find_names_left([image, name, symbolic], shown) == {}


def test_a_list_older_than_the_files(image, name, tmp_path):
    os.link(image, name)
    shown = _shown(image, name)
    os.link(image, tmp_path / "third.png")
    os.remove(name)
    _picture(tmp_path / "b" / "name.png", "blue")

    assert find_names_left([image], shown) == {image: None}


# --- The detection ---

@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(duplicatecache, "DUPLICATE_CACHE_PATH",
                        str(tmp_path / "db"))
    duplicate_cache = DuplicateCache()
    yield duplicate_cache
    duplicate_cache.lmdb_close()


def _detect(cache, *paths):
    """Return the pairs that a detection finds, as the window does it."""
    class Pool:
        def maxThreadCount(self):
            return 2

        def start(self, worker):
            worker.run()

    detector = DuplicateDetector(
        list(paths), cache, SimpleNamespace(get_pool=Pool), threshold=90,
        color_check=False)
    found, errors = [], []
    detector.duplicates_found.connect(found.extend)
    detector.detection_failed.connect(errors.append)
    detector.run()
    assert not errors
    return {frozenset((pair.path1, pair.path2)) for pair in found}


def _stored(cache, ignored):
    """Return the paths of the pending or ignored pairs."""
    pairs = cache.stored_pairs()[1 if ignored else 0].values()
    return {frozenset(split_pair(value.decode())[:2])
            for value, _sides in pairs}


@pytest.fixture
def names(tmp_path):
    """The paths of an image, of its second name (missing) and of a copy."""
    first = _picture(tmp_path / "a" / "image.png", "red")
    second = tmp_path / "b" / "name.png"
    copy = tmp_path / "b" / "copy.png"
    second.parent.mkdir()
    shutil.copy(first, copy)
    return first, str(second), str(copy)


@pytest.fixture
def linked(cache, names, link):
    """The same paths, once the pair is stored with the second name.

    The hash has the first one, and every image was compared with the others.
    """
    first, second, copy = names
    link(first, second)
    assert _detect(cache, *names) == {frozenset((first, copy))}
    assert _detect(cache, second, copy) == {frozenset((second, copy))}
    _detect(cache, first)
    assert len(_detect(cache, *names)) == 1
    assert _stored(cache, ignored=False) == {frozenset((second, copy))}
    return names


@LINKS
def test_a_pending_pair_is_found_without_the_name_it_has(cache, linked):
    first, second, copy = linked

    os.remove(second)  # With another program.

    assert _detect(cache, first, copy) == {frozenset((first, copy))}


@LINKS
def test_a_pending_pair_whose_name_has_another_image(cache, linked):
    first, second, copy = linked

    os.remove(second)
    Image.radial_gradient("L").save(second)

    for _ in range(2):
        assert _detect(cache, *linked) == {frozenset((first, copy))}


def test_the_pairs_of_a_scan_keep_their_order(cache, names, tmp_path):
    first, _second, copy = names
    other = _picture(tmp_path / "c" / "other.png", "red")
    paths = (first, copy, other)
    _detect(cache, *paths)
    pairs = {(first, copy), (other, first), (copy, other)}
    for pair in pairs:
        cache.mark_as_pending(*pair, False)
        cache.mark_as_pending(*pair, similarity=95)
    scanned = {(device, inode): path for path, device, inode in _shown(*paths)}

    found = cache.get_all_pending_duplicates(paths, scanned_files=scanned)

    assert {(str(pair.path1), str(pair.path2)) for pair in found} == pairs


# --- Deleting a name in the application ---

@pytest.fixture
def window(tmp_path, cache, monkeypatch):
    """The main window, with the duplicate cache."""
    for constant in ("CONFIG_PATH", "HISTORY_PATH", "BOOKMARKS_PATH"):
        monkeypatch.setattr(app, constant, str(tmp_path / constant.lower()))
    monkeypatch.setattr(imagescanner, "APP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(imagescanner, "CACHE_PATH", str(tmp_path / "data/cache"))
    monkeypatch.setattr(filesystemwatcher, "HAVE_WATCHDOG", False)
    monkeypatch.setattr(metadatamanager, "set_app_modified_callback",
                        lambda _: None)
    monkeypatch.setattr(app.MainWindow, "save_config", lambda self: None)
    monkeypatch.setattr(QMessageBox, "exec", lambda _self: QMessageBox.Yes)
    thumbnails = imagescanner.ThumbnailCache()
    win = app.MainWindow(
        thumbnails, [], imagescanner.ThreadPoolManager(), cache)
    yield win
    win.perform_shutdown()
    win.deleteLater()
    QApplication.processEvents()
    thumbnails.lmdb_close()


def _load(win, *paths):
    """Show some images in the main window."""
    win.found_items_data = []
    for path in paths:
        info = os.stat(path)
        win.found_items_data.append(
            (path, None, info.st_mtime, [], 0, info.st_ino, info.st_dev))
    win._known_paths = set(paths)
    win.rebuild_view(full_reset=True)


def _trash(monkeypatch, folder):
    """Make the trash a folder of the same disk, where links stay links."""
    def run(command, **_kwargs):
        folder.mkdir(exist_ok=True)
        for path in command[command.index("trash") + 1:]:
            if path != "--":
                os.rename(path, folder / f"{len(os.listdir(folder))}.png")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(app.subprocess, "run", run)


def _delete(win, how, *paths):
    """Delete some images in each of the ways of the application."""
    if how == "selection":
        win.delete_current_image(permanent=True, paths=list(paths))
    else:
        for path in paths:
            win.delete_file_by_path(path, permanent=how != "trash")
    assert not any(map(os.path.lexists, paths))


WAYS = pytest.mark.parametrize("how", ["selection", "path", "trash"])


@WAYS
@LINKS
def test_deleting_a_name_shown_with_another(window, cache, names, link, how,
                                            monkeypatch, tmp_path):
    _trash(monkeypatch, tmp_path / "trash")
    first, second, copy = names
    link(first, second)
    _load(window, *names)
    _detect(cache, second, copy)
    third = _picture(tmp_path / "c" / "third.png", "red")
    cache.mark_as_exception(second, third, similarity=100)

    _delete(window, how, second)

    # Both pairs have the other name already, and no detection is needed.
    assert _stored(cache, ignored=False) == {frozenset((first, copy))}
    assert _stored(cache, ignored=True) == {frozenset((first, third))}
    assert _detect(cache, first, copy, third) == {
        frozenset((first, copy)), frozenset((copy, third))}


@WAYS
def test_deleting_a_name_when_the_other_is_not_shown(
        window, cache, names, how, monkeypatch, tmp_path):
    _trash(monkeypatch, tmp_path / "trash")
    first, second, copy = names
    os.link(first, second)
    assert _detect(cache, *names) == {frozenset((first, copy))}
    cache.mark_as_exception(first, copy, similarity=100)
    cache.mark_as_pending(first, copy, False)
    _load(window, first)

    _delete(window, how, first)

    assert _detect(cache, second, copy) == set()
    assert _stored(cache, ignored=True) == {frozenset((second, copy))}


def test_deleting_a_symbolic_link_to_another_folder(window, cache, names):
    first, second, copy = names
    os.symlink(first, second)
    _detect(cache, second, copy)
    cache.mark_as_exception(second, copy, similarity=100)
    _load(window, second, copy)

    _delete(window, "path", second)

    assert _stored(cache, ignored=True) == {frozenset((first, copy))}
    # Nor does the maintenance take it for a pair of a deleted image.
    maintenance = HashesMaintenance(cache)
    maintenance.run()
    assert _stored(cache, ignored=True) == {frozenset((first, copy))}


# Not in the trash: what it has is still a name of the image.
@pytest.mark.parametrize("how", ["selection", "path"])
@LINKS
def test_deleting_every_name_forgets_the_pairs(window, cache, names, link, how):
    first, second, copy = names
    link(first, second)
    _load(window, *names)
    _detect(cache, *names)
    cache.mark_as_exception(first, copy, similarity=100)

    # The target of the symbolic link is the last one.
    _delete(window, how, second, first)

    assert _stored(cache, ignored=True) == set()
    assert _stored(cache, ignored=False) == set()
