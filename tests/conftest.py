import gc
import os
import sys

# Run Qt without a real display. Tests that open windows on a live Wayland
# session can break the compositor connection ("toplevel id is already
# used"), which makes Qt abort the whole run. Set QT_QPA_PLATFORM explicitly
# to test against a real platform. It must be set before Qt is imported.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# Load no input method. The fcitx5 plugin answers its D-Bus calls
# asynchronously and crashes the run (SIGSEGV in inputContextCreated) when
# the reply arrives after the test has destroyed the window that asked.
os.environ["QT_IM_MODULE"] = "none"

# Run the applications in English (the source language) regardless of the
# user's locale or configured language, so assertions on UI texts are
# deterministic. Tests that check translations use the ui_language fixture.
os.environ["BAGHEERA_LANG"] = "en"

import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from shiboken6 import Shiboken  # noqa: E402

sys.path.insert(
    0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../src')))

# Keep the tests away from the duplicate cache, the similarity vectors, the
# list of mount points, the bookmarks, the history, the layouts and the
# settings of Bagheera Search of the user. The other modules copy these paths
# when they are imported, so they are changed first.
from bagheerasearch.core import savedsearches  # noqa: E402
from bagheeraview.core import constants  # noqa: E402

_USER_DATA_DIR = tempfile.TemporaryDirectory(prefix="bagheera-tests-")
constants.DUPLICATE_CACHE_PATH = os.path.join(
    _USER_DATA_DIR.name, "duplicates")
constants.FAISS_EMBEDDINGS_DB_PATH = os.path.join(
    _USER_DATA_DIR.name, "faiss_embeddings.db")
constants.MOUNT_POINTS_PATH = os.path.join(
    _USER_DATA_DIR.name, "mount_points.json")
constants.BOOKMARKS_PATH = os.path.join(_USER_DATA_DIR.name, "favorites.json")
constants.HISTORY_PATH = os.path.join(_USER_DATA_DIR.name, "history.json")
constants.LAYOUTS_DIR = os.path.join(_USER_DATA_DIR.name, "layouts")
constants.SEARCH_CONFIG_PATH = os.path.join(_USER_DATA_DIR.name, "bagheeraguirc")

# Nor do they see the plugins of the user, which are programs.
from bagheerainfo.core import plugins  # noqa: E402

plugins.PLUGINS_DIR = os.path.join(_USER_DATA_DIR.name, "plugins")

# Nor do they add thumbnails to those of the desktop of the user.
from bagheeragui.gui import thumbnails  # noqa: E402

thumbnails.CACHE_FOLDER = os.path.join(_USER_DATA_DIR.name, "thumbnails")

# One QApplication for the whole session. Many fixtures use
# "QApplication.instance() or QApplication([])"; when the first of them ran
# with no application yet, the instance was only referenced by that fixture
# and was destroyed after the test, while widgets and pending events from it
# were still alive. The next test processing events then crashed
# (segmentation fault). Keeping a module-level reference avoids that.
_QAPP = QApplication.instance() or QApplication([])

# Run the garbage collector only on the main thread. Tests leave Qt objects
# (whole main windows) in reference cycles; when an automatic collection
# was triggered by an allocation in a worker thread (e.g. the image
# scanner), Python destroyed those widgets outside the GUI thread and Qt
# crashed with a segmentation fault at a random later test.
gc.disable()


def _windows():
    """Return the windows that nothing else destroys.

    Not those Qt makes itself, nor the popups: a QCompleter deletes its own,
    and the process crashes if it was already deleted.
    """
    return {window for window in QApplication.topLevelWidgets()
            if window.parent() is None and Shiboken.createdByPython(window)
            and window.windowType() != Qt.Popup}


@pytest.fixture(autouse=True)
def _collect_garbage_on_main_thread():
    before = _windows()
    yield
    # Destroy the windows the test left, also those only closed. The ones of
    # the fixtures shared by several tests were there before.
    for window in _windows() - before:
        window.deleteLater()
    before.clear()
    # Outside an event loop processEvents() does not delete the objects given
    # to deleteLater(). The windows of the earlier tests stayed alive, and a
    # new main window, which restyles every widget, took 12 s instead of 0.5.
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    gc.collect()


@pytest.fixture(scope="session", autouse=True)
def _wait_for_threads():
    """Wait for the threads that the closed windows left to finish alone.

    The settings dialog leaves the check of the models running, for example.
    Like the application (see application_exit), the process must not end
    before them: it aborted now and then, after passing all the tests.
    """
    yield
    utils = sys.modules.get("bagheeraview.core.utils")
    for thread in utils.lingering_threads() if utils is not None else ():
        thread.wait(10000)


@pytest.fixture(autouse=True)
def _isolate_search_settings(monkeypatch):
    """Keep the windows of Bagheera Search from reading the user's settings.

    They look there for the tags renamed in other applications.
    """
    gui = sys.modules.get("bagheeragui.gui.app")
    if gui is not None:
        monkeypatch.setattr(gui, "CONFIG_PATH", constants.SEARCH_CONFIG_PATH)


@pytest.fixture(autouse=True)
def _release_similar_index():
    """Do not let a test reuse the similarity index kept by another one."""
    yield
    faiss_worker = sys.modules.get("bagheeraview.core.faiss_worker")
    if faiss_worker is not None:
        faiss_worker.release_similar_index()


@pytest.fixture(autouse=True)
def _isolate_baloo_index(monkeypatch):
    """Keep combined searches from reading the user's Baloo index.

    They sort their results by the modification time in the index; the
    fake document ids of the tests would read the times of real files. With
    the same time for every file, the results keep the order in which the
    searches found them. Tests of the order patch get_mtimes themselves.
    The folder of --directory is not looked for in the index either: the
    fake index of each test gets the folder in every query. Nor are the
    folders that hold every file, the files counted whose width or height is
    in the range of a HAVING or that have a mime type, nor the tags and the
    values of the files read.
    """
    import importlib
    search_module = importlib.import_module(
        "bagheerasearch.core.search_lib.search")
    monkeypatch.setattr(search_module, "get_mtimes",
                        lambda file_ids: [0] * len(file_ids))
    monkeypatch.setattr(search_module, "top_folders", lambda: [])
    monkeypatch.setattr(search_module, "has_folder_id", lambda path: False)
    # Every range of numbers is looked for by Baloo.
    monkeypatch.setattr(search_module, "get_range_counts",
                        lambda name, accepts: None)
    monkeypatch.setattr(search_module, "has_slow_mime_type", lambda words: False)
    # The newest results are not looked for in the last days first.
    monkeypatch.setattr(search_module, "_MOST_NEWEST", 0)
    monkeypatch.setattr(search_module, "get_newest_day", lambda files, most: None)
    # "tags:text" is left to HAVING, which is evaluated on every file.
    monkeypatch.setattr(search_module, "list_tags", lambda: None)
    monkeypatch.setattr(search_module, "get_value_keys",
                        lambda file_ids, needs: [])
    # Renaming a tag in the saved searches does not know the other tags.
    monkeypatch.setattr(savedsearches, "_indexed_tags", lambda: None)


@pytest.fixture
def having_is_evaluated(monkeypatch):
    """Evaluate the HAVING expressions that Baloo resolves by itself too.

    A fake Baloo that does not look at the terms of its queries gives files
    that they leave out, which the search takes for good.
    """
    import importlib
    search_module = importlib.import_module(
        "bagheerasearch.core.search_lib.search")
    monkeypatch.setattr(search_module, "_baloo_exact", lambda func: False)


@pytest.fixture(autouse=True)
def _do_not_load_the_wrapper_ahead(monkeypatch):
    """Keep main() from loading the wrapper, and with it the Qt of the
    system, in the process of the tests, which has that of PySide6."""
    from bagheerasearch.core import app
    monkeypatch.setattr(app, "load_ahead", lambda: None)


@pytest.fixture(autouse=True)
def _keep_user_folders(monkeypatch):
    """Keep the main functions from moving the user's folders of old versions."""
    from bagheerainfo.core import paths
    monkeypatch.setattr(paths, "migrate_legacy_dirs", lambda: None)


@pytest.fixture(autouse=True)
def _isolate_library_settings(monkeypatch):
    """Keep the user's configuration from walking real folders.

    APP_CONFIG is loaded from the user's configuration file. With "Only in
    displayed images" unchecked there, every main window created by a test
    would walk the user's whitelist folders (possibly slow mounts). Tests
    that need the library set these values themselves.
    """
    from bagheeraview.core.constants import APP_CONFIG
    monkeypatch.setitem(APP_CONFIG, "region_browser_displayed_only", True)
    # The full library without folders nor visible tag filters, and no
    # scopes (an active scope of the user would replace the full library).
    monkeypatch.setitem(APP_CONFIG, "library", {})
    monkeypatch.setitem(APP_CONFIG, "library_scope", "")
    monkeypatch.setitem(APP_CONFIG, "library_scopes", {})
    # The user may have chosen not to be asked before deleting a duplicate.
    monkeypatch.setitem(APP_CONFIG, "duplicate_confirm_delete", True)


@pytest.fixture(scope="session")
def _session_tag_information_path(tmp_path_factory):
    return str(tmp_path_factory.mktemp("tag_information") / "db")


@pytest.fixture(autouse=True)
def _isolate_tag_information(monkeypatch, _session_tag_information_path):
    """Keep tests away from the user's tag information and aliases.

    Main windows open the tag information store at its default path. One
    store is shared by the whole session (stores are never closed, so one per
    test would exhaust the file descriptors); tests that write to the store
    use their own path.
    """
    from bagheeraview.core import tag_information, widgets
    from bagheerasearch.tools.alias_tools import alias_tools
    from bagheerasearch.tools.entity_tools import entity_tools
    monkeypatch.setattr(tag_information, "TAG_INFO_DB_PATH",
                        _session_tag_information_path)
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH",
                        _session_tag_information_path)
    # What Bagheera Search reads; another path, since LMDB does not allow
    # opening the store of the main windows twice in this process.
    monkeypatch.setattr(alias_tools, "DEFAULT_TAG_INFO_PATH",
                        _session_tag_information_path + "-search")
    # The names harvest of Bagheera Search and Bagheera Manager (missing).
    monkeypatch.setattr(entity_tools, "DEFAULT_HARVEST_PATH",
                        _session_tag_information_path + "-harvest.json")
    monkeypatch.setattr(entity_tools, "DEFAULT_NAMES_TABLE_PATH",
                        _session_tag_information_path + "-table.mdb")


@pytest.fixture(autouse=True)
def _isolate_person_recognition(monkeypatch, tmp_path):
    """Keep tests away from the user's person recognition database.

    Renaming, moving and deleting images update the reference faces of the
    shared database. The default database path points to a folder of the
    test that does not exist, so those updates do nothing unless a test
    creates the database there.
    """
    from bagheeraview.core import personrecognition
    monkeypatch.setattr(personrecognition, "PERSON_RECOGNITION_PATH",
                        str(tmp_path / "person_recognition"))
    monkeypatch.setattr(personrecognition.PersonRecognitionDB, "_instance",
                        None)


PO_DIR = Path(__file__).resolve().parent.parent / "po"


@pytest.fixture(scope="session")
def compiled_catalogs(tmp_path_factory):
    """Compile every po/<lang>/<domain>.po and return the locale directory."""
    if shutil.which("msgfmt") is None:
        pytest.skip("msgfmt (gettext-tools) is not installed")
    locale_dir = tmp_path_factory.mktemp("locale")
    for po_file in PO_DIR.glob("*/*.po"):
        out_dir = locale_dir / po_file.parent.name / "LC_MESSAGES"
        out_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["msgfmt", "--check", "-o", str(out_dir / f"{po_file.stem}.mo"),
             str(po_file)], check=True)
    return locale_dir


@pytest.fixture
def ui_language(compiled_catalogs, monkeypatch):
    """Return a function that switches the applications to a language.

    It applies to every i18n module (bagheeraview, bagheeragui,
    bagheerasearch, bagheeratags, bagheerainfo and bagheeramanager). The
    catalogs are compiled from the po/ sources, and English is restored
    after the test.
    """
    from bagheeragui.gui import i18n as gui_i18n
    from bagheerainfo.gui import i18n as info_i18n
    from bagheeramanager.gui import i18n as manager_i18n
    from bagheerasearch.core import i18n as search_i18n
    from bagheeratags.gui import i18n as tags_i18n
    from bagheeraview.core import i18n as view_i18n

    modules = (view_i18n, gui_i18n, search_i18n, tags_i18n, info_i18n,
               manager_i18n)
    for module in modules:
        monkeypatch.setattr(module, "_locale_dirs", lambda: [compiled_catalogs])

    def set_language(language):
        for module in modules:
            module.set_language(language)

    yield set_language
    set_language("en")
