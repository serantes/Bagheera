"""Region browser inside the main window: page switching, shortcuts,
incremental refresh, viewers navigating regions and LMDB storage."""
import os
import struct
import time

import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bagheeraview.core import (
    app, constants, filesystemwatcher, imagelibrary, imagescanner, metadatamanager,
    regionindex, regionutils)
from bagheeraview.core.constants import (
    CACHE_WRITE_REGION_CROP_MARKER, CACHE_WRITE_REGIONS_MARKER)
from bagheeraview.core.regionutils import (
    RegionSelection, file_cache_key, regions_from_dicts, regions_to_json)


def _wait_for(predicate, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.01)
    return predicate()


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
    monkeypatch.setattr(
        regionutils, "get_region_roots",
        lambda key, config=None: {"person_tags": ["Person"]}.get(key, []))
    cache = imagescanner.ThumbnailCache()
    win = app.MainWindow(cache, [], imagescanner.ThreadPoolManager(), None)
    try:
        yield win
    finally:
        win.perform_shutdown()
        win.deleteLater()
        qapp.processEvents()


@pytest.fixture
def photos(tmp_path, monkeypatch):
    """Two images with face regions served as XMP data."""
    regions = {}
    paths = []
    for name, faces in (("a.jpg", [("Joe", 0.3)]),
                        ("b.jpg", [("Joe", 0.2), ("Ann", 0.7)])):
        path = tmp_path / name
        Image.new("RGB", (800, 400), (200, 50, 50)).save(path)
        regions[str(path)] = [
            {"name": face, "type": "Face", "x": x, "y": 0.5, "w": 0.2, "h": 0.4}
            for face, x in faces]
        paths.append(str(path))
    monkeypatch.setattr(
        regionindex.XmpManager, "load_regions",
        staticmethod(lambda path, strict=False:
                     [dict(r) for r in regions.get(path, [])]))
    return paths, regions


def _load(window, paths, tags):
    window.found_items_data = [
        (path, None, os.stat(path).st_mtime, tags[path], 0,
         os.stat(path).st_ino, os.stat(path).st_dev)
        for path in paths]
    window._visible_paths_cache = None


def _show(window, selection):
    browser = window.region_browser
    browser.show_selection(selection)
    assert _wait_for(lambda: not browser.index.is_loading()
                     and browser.model.region_count() > 0)
    browser.index.flush()
    QApplication.processEvents()
    return browser


def test_region_page_replaces_and_restores_the_image_view(window, photos):
    paths, _regions = photos
    _load(window, paths, {paths[0]: ["Person/Joe"],
                          paths[1]: ["Person/Joe", "Person/Ann"]})
    browser = _show(window, RegionSelection("Face", "Person/Joe"))
    assert window.central_stack.currentWidget() is browser.page
    assert window.is_region_view_active()
    assert [row.path for row in browser.model.region_rows()] == paths
    assert "Person/Joe" in browser.page.title_label.text()

    browser.leave()
    assert window.central_stack.currentWidget() is window._thumbnail_area


def test_region_read_failure_is_visible(window):
    browser = window.region_browser
    browser.index.read_failed.emit("/photos/a.jpg", "storage unavailable")
    assert "/photos/a.jpg" in browser.page.status_label.text()
    assert "storage unavailable" in browser.page.status_label.text()
    browser._on_progress(1, 1)
    assert browser._region_error == ""
    assert not window.is_region_view_active()


def test_file_shortcuts_do_not_touch_the_hidden_image_selection(
        window, photos, monkeypatch):
    paths, _regions = photos
    _load(window, paths, {paths[0]: ["Person/Joe"], paths[1]: ["Person/Joe"]})
    _show(window, RegionSelection("Face", "Person/Joe"))
    deleted = []
    monkeypatch.setattr(window, "delete_current_image",
                        lambda permanent=None: deleted.append(permanent))
    controller = window.shortcut_controller
    controller._actions["move_to_trash"]()
    controller._actions["delete_permanently"]()
    assert deleted == []

    controller._actions["select_all"]()
    assert len(window.region_browser.selected_rows()) == 2
    controller._actions["select_none"]()
    assert window.region_browser.selected_rows() == []
    controller._actions["last_image"]()
    assert window.region_browser.current_path() == paths[1]
    controller._actions["first_image"]()
    assert window.region_browser.current_path() == paths[0]

    window.region_browser.leave()
    controller._actions["move_to_trash"]()
    assert deleted == [None]


def test_rename_refreshes_rows_without_regenerating_thumbnails(window, photos):
    paths, regions = photos
    tags = {paths[0]: ["Person/Joe"], paths[1]: ["Person/Joe", "Person/Ann"]}
    _load(window, paths, tags)
    browser = _show(window, RegionSelection("Face", "Person"))
    model = browser.model
    ann = next(row for row in model.region_rows() if row.tag == "Person/Ann")
    resets = []
    model.modelReset.connect(lambda: resets.append(True))

    # The viewer renames Ann to Anna: XMP written, then the file tags.
    renamed = [dict(r) for r in regions[paths[1]]]
    renamed[1]["name"] = "Anna"
    from bagheeraview.core import xmpmanager
    xmpmanager.notify_regions_saved(paths[1], renamed)
    window._update_internal_data(paths[1], tags=["Person/Joe", "Person/Anna"])
    browser.index.flush()
    QApplication.processEvents()

    assert not resets
    anna = next(row for row in model.region_rows() if row.tag == "Person/Anna")
    assert anna.key == ann.key and anna.rid == ann.rid
    assert not any(row.tag == "Person/Ann" for row in model.region_rows())


def test_double_click_opens_a_viewer_that_navigates_regions(window, photos):
    paths, _regions = photos
    _load(window, paths, {paths[0]: ["Person/Joe"],
                          paths[1]: ["Person/Joe", "Person/Ann"]})
    browser = _show(window, RegionSelection("Face"))
    rows = browser.model.region_rows()
    position = browser.model.row_of_rid(rows[1].rid)
    viewer = browser.open_index(browser.model.index(position, 0))
    try:
        assert viewer is not None
        # One entry per region: b.jpg appears twice.
        assert viewer.controller.image_list == [row.path for row in rows]
        assert viewer.controller.index == 1
        assert viewer.region_keys == [row.rid for row in rows]
        _wait_for(lambda: viewer.focused_region() is not None)
        assert viewer.focused_region()["x"] == pytest.approx(rows[1].region.x)

        # Navigating the viewer selects the region in the region view.
        viewer.next_image()
        QApplication.processEvents()
        assert browser.current_row().rid == rows[2].rid

        # Filtering the images does not replace the viewer's region list.
        window.update_viewers_filter([paths[0]])
        assert viewer.controller.image_list == [row.path for row in rows]
        # Neither does loading them again, nor those of another folder.
        viewer.update_image_list(sorted([*paths, "/other.jpg"]))
        assert viewer.controller.image_list == [row.path for row in rows]
        assert viewer.focused_region()["x"] == pytest.approx(rows[2].region.x)

        # Deleting a file drops all its region entries.
        viewer.forget_images([paths[1]])
        assert viewer.controller.image_list == [paths[0]]
        assert [path for path, _region in viewer.region_focus] == [paths[0]]
        assert viewer.region_keys == [row.rid for row in rows
                                      if row.path == paths[0]]
    finally:
        viewer.close()
        QApplication.processEvents()


def test_new_search_leaves_the_region_view(window, photos, monkeypatch):
    paths, _regions = photos
    _load(window, paths, {paths[0]: ["Person/Joe"], paths[1]: ["Person/Joe"]})
    _show(window, RegionSelection("Face", "Person/Joe"))
    monkeypatch.setattr(window, "start_scan", lambda *args, **kwargs: None)
    window.process_term(f"file:/{os.path.dirname(paths[0])}")
    assert not window.is_region_view_active()


def test_lmdb_region_records_and_orphan_cleanup(window, photos):
    paths, _regions = photos
    cache = window.cache
    st = os.stat(paths[0])
    regions = regions_from_dicts([
        {"name": "Joe", "type": "Face", "x": 0.3, "y": 0.5, "w": 0.2, "h": 0.4}])
    file_key = file_cache_key(st.st_dev, st.st_ino)
    live_key = f"{file_key}-{regions[0].geom}-m0"
    stale_key = f"{file_key}-0123456789abcdef-m0"
    missing_key = "1-0000000000000000-0123456789abcdef-m0"
    cache._batch_write_to_lmdb([
        (st.st_dev, struct.pack('Q', st.st_ino), None, st.st_ctime,
         CACHE_WRITE_REGIONS_MARKER, paths[0], regions_to_json(regions)),
        (0, live_key.encode(), None, st.st_mtime,
         CACHE_WRITE_REGION_CROP_MARKER, paths[0], b"png"),
        (0, stale_key.encode(), None, st.st_mtime,
         CACHE_WRITE_REGION_CROP_MARKER, paths[0], b"png"),
        (0, missing_key.encode(), None, 1.0,
         CACHE_WRITE_REGION_CROP_MARKER, "/missing.jpg", b"png"),
    ])
    stamp, path, payload = cache.get_regions_record(file_key)
    assert (stamp, path) == (st.st_ctime, paths[0])
    assert regionutils.regions_from_json(payload) == regions
    assert cache.get_region_crop(live_key) == (st.st_mtime, paths[0], b"png")

    assert cache._clean_region_orphans() == 2
    assert cache.get_region_crop(live_key) is not None
    assert cache.get_region_crop(stale_key) is None
    assert cache.get_region_crop(missing_key) is None
    assert cache.get_regions_record(file_key) is not None


def test_tag_list_offers_region_tags_only(window):
    assert regionutils.region_type_for_tag("Person/Joe") == "Face"
    assert regionutils.region_type_for_tag("Places/Home") is None


def test_regions_tab_shows_counts(window, photos):
    paths, _regions = photos
    _load(window, paths, {paths[0]: ["Person/Joe"],
                          paths[1]: ["Person/Joe", "Person/Ann"]})
    window._sidebar_ready = True
    window.main_dock.show()
    window.open_sidebar_tab(window.regions_tab)
    window._ensure_sidebar_tab(window.regions_tab)
    window._update_regions_tab_state()
    browser = window.region_browser
    assert _wait_for(lambda: not browser.index.is_loading())
    browser.index.flush()
    browser._refresh_tree()
    tree = browser.tree.tree
    labels = []
    for top in range(tree.topLevelItemCount()):
        item = tree.topLevelItem(top)
        labels.append(item.text(0))
        stack = [item.child(i) for i in range(item.childCount())]
        while stack:
            child = stack.pop(0)
            labels.append(child.text(0))
            stack.extend(child.child(i) for i in range(child.childCount()))
    assert labels[0] == "Face (3)"
    assert "Person (3)" in labels and "Joe (2)" in labels and "Ann (1)" in labels

    # Clicking a node shows its regions.
    item = next(browser.tree._items[node] for node in browser.tree._items
                if node[1] == "Person/Ann")
    browser.tree._on_item_clicked(item, 0)
    assert window.is_region_view_active()
    assert [row.tag for row in browser.model.region_rows()] == ["Person/Ann"]


def test_group_by_is_disabled_in_the_region_view(window, photos):
    paths, _regions = photos
    _load(window, paths, {paths[0]: ["Person/Joe"], paths[1]: ["Person/Joe"]})
    assert window.view_mode_combo.isEnabled()
    browser = _show(window, RegionSelection("Face", "Person/Joe"))
    assert not window.view_mode_combo.isEnabled()
    browser.leave()
    assert window.view_mode_combo.isEnabled()


def _open_regions_tab(window):
    window._sidebar_ready = True
    window.main_dock.show()
    window.open_sidebar_tab(window.regions_tab)
    window._ensure_sidebar_tab(window.regions_tab)
    window._update_regions_tab_state()
    return window.region_browser


def _wait_for_library(browser):
    assert _wait_for(lambda: not browser._library_scanning
                     and not browser.index.is_loading())
    browser.index.flush()
    QApplication.processEvents()


def test_tree_keeps_the_focus_while_browsed_with_the_keyboard(window, photos):
    paths, _regions = photos
    _load(window, paths, {paths[0]: ["Person/Joe"],
                          paths[1]: ["Person/Joe", "Person/Ann"]})
    browser = _open_regions_tab(window)
    assert _wait_for(lambda: not browser.index.is_loading())
    browser.index.flush()
    browser._refresh_tree()
    window.show()
    window.activateWindow()
    tree = browser.tree.tree
    tree.setFocus()
    assert _wait_for(tree.hasFocus)
    # The tree makes its first node current when it gets the focus.
    assert browser.selection() == RegionSelection("Face")
    assert window.is_region_view_active()
    assert tree.hasFocus()

    QTest.keyClick(tree, Qt.Key_Down)
    QTest.keyClick(tree, Qt.Key_Right)
    assert browser.selection() == RegionSelection("Face", "Person/Ann")
    # End and Home are the "last image" and "first image" shortcuts out of
    # the tree.
    QTest.keyClick(tree, Qt.Key_End)
    assert browser.selection() == RegionSelection("Face", "Person/Joe")
    QTest.keyClick(tree, Qt.Key_Left)
    assert browser.selection() == RegionSelection("Face", "Person")
    QTest.keyClick(tree, Qt.Key_Home)
    assert browser.selection() == RegionSelection("Face")
    assert tree.hasFocus()

    QTest.keyClick(tree, Qt.Key_Return)
    assert browser.view.hasFocus()


def test_all_regions_of_the_library(window, photos, tmp_path, monkeypatch):
    """Unchecking "Only in displayed images" shows the whitelist images."""
    paths, regions = photos
    tags = {paths[0]: ["Person/Joe"], paths[1]: ["Person/Joe", "Person/Ann"]}
    monkeypatch.setitem(app.APP_CONFIG, "library", {"whitelist": [str(tmp_path)]})
    monkeypatch.setitem(app.APP_CONFIG, "region_browser_displayed_only", True)
    # Files outside the current set get their tags with their regions.
    monkeypatch.setattr(
        regionindex, "load_common_metadata",
        lambda path: type("Result", (), {"tags": list(tags.get(path, [])),
                                         "rating": 0})())
    _load(window, paths[:1], tags)  # Only a.jpg is displayed.
    browser = _open_regions_tab(window)
    check = browser.tree.displayed_only_check
    assert check.isChecked()
    assert browser.tree.layout().itemAt(0).widget() is check

    browser.show_selection(RegionSelection("Face", "Person/Joe"))
    _wait_for(lambda: not browser.index.is_loading())
    browser.index.flush()
    assert [row.path for row in browser.model.region_rows()] == paths[:1]

    check.setChecked(False)
    assert app.APP_CONFIG["region_browser_displayed_only"] is False
    _wait_for_library(browser)
    assert [row.path for row in browser.model.region_rows()] == paths
    browser._refresh_tree()
    face = browser.tree._items[("Face", None, False)]
    assert face.text(0) == "Face (3)"

    # Renaming a region of a file outside the current set (b.jpg).
    renamed = [dict(r) for r in regions[paths[1]]]
    renamed[1]["name"] = "Anna"
    from bagheeraview.core import xmpmanager
    xmpmanager.notify_regions_saved(paths[1], renamed)
    tags[paths[1]] = ["Person/Joe", "Person/Anna"]
    window.update_metadata_for_path(paths[1], {"tags": tags[paths[1]],
                                               "rating": 0})
    browser.show_selection(RegionSelection("Face", "Person"))
    browser.index.flush()
    QApplication.processEvents()
    assert sorted(row.tag for row in browser.model.region_rows()) == [
        "Person/Anna", "Person/Joe", "Person/Joe"]

    # Back to the displayed images.
    check.setChecked(True)
    assert app.APP_CONFIG["region_browser_displayed_only"] is True
    assert [row.path for row in browser.model.region_rows()] == paths[:1]


def test_library_needs_a_whitelist(window, monkeypatch):
    monkeypatch.setitem(app.APP_CONFIG, "library", {})
    monkeypatch.setitem(app.APP_CONFIG, "region_browser_displayed_only", True)
    browser = _open_regions_tab(window)
    browser.tree.displayed_only_check.setChecked(False)
    assert not browser._library_scanning
    assert "whitelist" in browser.tree.status_label.text()


def test_leaving_the_library_does_not_wait_for_a_slow_folder(
        window, tmp_path, monkeypatch):
    """A folder on a slow mount can take minutes to list: never wait."""
    import threading
    listing = threading.Event()
    release = threading.Event()

    def slow_walk(settings, should_stop=None, extensions=None):
        listing.set()
        release.wait(10)  # A folder being listed (cannot be interrupted).
        yield from ()

    monkeypatch.setattr(imagelibrary, "iter_library_images", slow_walk)
    monkeypatch.setitem(app.APP_CONFIG, "library", {"whitelist": [str(tmp_path)]})
    browser = _open_regions_tab(window)
    try:
        browser.tree.displayed_only_check.setChecked(False)
        assert listing.wait(5)
        started = time.monotonic()
        browser.tree.displayed_only_check.setChecked(True)
        assert time.monotonic() - started < 1.0
        # The scanner leaves the folder listing behind and ends at once, so
        # stopping the browser (application shutdown) does not wait either.
        assert _wait_for(lambda: not browser._retired_scanners, timeout=2.0)
        assert not release.is_set()  # Still listing the folder.
    finally:
        release.set()


@pytest.fixture
def tag_editor(window, tmp_path, monkeypatch):
    """The Tags tab of the window, without the user's tag databases."""
    from bagheeraview.core import widgets
    monkeypatch.setattr(widgets.TagEditWidget, "load_available_tags",
                        lambda self: None)
    monkeypatch.setattr(widgets.TagEditWidget,
                        "_migrate_legacy_tag_information", lambda self: None)
    monkeypatch.setattr(widgets, "TAG_INFO_DB_PATH",
                        str(tmp_path / "tag-info-db"))
    editor = window._ensure_sidebar_tab(window.tag_edit_widget)
    editor.available_tags = ["Events/Party", "Places/Home"]
    return editor


def _disk_tags(path):
    raw = metadatamanager.XattrManager.get_attribute(
        path, constants.XATTR_NAME) or ""
    return sorted(tag for tag in raw.split(",") if tag)


def _write_tags(tags):
    for path, path_tags in tags.items():
        metadatamanager.XattrManager.set_attribute(
            path, constants.XATTR_NAME, ",".join(path_tags))


def _check_tag(editor, tag):
    from PySide6.QtCore import Qt
    nodes = editor.item_mapping[tag]
    (nodes[0] or nodes[1]).setCheckState(Qt.Checked)


def test_tag_editor_edits_the_images_of_the_selected_regions(
        window, photos, tag_editor, tmp_path):
    """Tags applied to selected regions go to their images, never to the
    hidden image selection."""
    from PySide6.QtCore import QItemSelectionModel
    paths, _regions = photos
    other = str(tmp_path / "c.jpg")
    Image.new("RGB", (80, 40)).save(other)
    tags = {paths[0]: ["Person/Joe"], paths[1]: ["Person/Ann", "Person/Joe"],
            other: ["Places/Home"]}
    _write_tags(tags)
    _load(window, paths + [other], tags)
    window.rebuild_view(full_reset=True)
    # An image selected before showing the regions (hidden afterwards).
    hidden = window.proxy_model.mapFromSource(app._model_index(
        window._path_to_model_index[other]))
    window.thumbnail_view.selectionModel().select(
        hidden, QItemSelectionModel.ClearAndSelect)
    assert tag_editor.file_paths == [other]

    browser = _show(window, RegionSelection("Face", "Person/Joe"))
    assert tag_editor.file_paths == []  # No region selected yet.
    browser.select_all()
    assert tag_editor.file_paths == paths

    _check_tag(tag_editor, "Events/Party")
    tag_editor.save_changes()
    assert _disk_tags(paths[0]) == ["Events/Party", "Person/Joe"]
    assert _disk_tags(paths[1]) == ["Events/Party", "Person/Ann", "Person/Joe"]
    assert _disk_tags(other) == ["Places/Home"]
    assert window._model_item_of(paths[0]).data(app.TAGS_ROLE) == [
        "Events/Party", "Person/Joe"]
    assert window._model_item_of(other).data(app.TAGS_ROLE) == [
        "Places/Home"]
    # The editor still shows the files of the regions, with their new tags.
    assert tag_editor.file_paths == paths
    assert tag_editor.original_tags_per_file[paths[0]] == {
        "Events/Party", "Person/Joe"}

    # Back to the images: the editor follows the image selection again.
    browser.leave()
    assert tag_editor.file_paths == [other]


def test_tag_and_rating_of_regions_outside_the_current_set(
        window, photos, tag_editor, tmp_path, monkeypatch):
    """Library mode: the selected region's image is not in the current set."""
    from bagheeraview.core import widgets
    paths, _regions = photos
    tags = {paths[0]: ["Person/Joe"], paths[1]: ["Person/Ann", "Person/Joe"]}
    _write_tags(tags)
    monkeypatch.setitem(app.APP_CONFIG, "library", {"whitelist": [str(tmp_path)]})
    _load(window, paths[:1], tags)  # Only a.jpg is displayed.
    browser = _open_regions_tab(window)
    browser.tree.displayed_only_check.setChecked(False)
    _wait_for_library(browser)
    browser.show_selection(RegionSelection("Face", "Person/Ann"))
    browser.index.flush()
    QApplication.processEvents()
    browser.select_all()
    assert tag_editor.file_paths == [paths[1]]

    _check_tag(tag_editor, "Places/Home")
    tag_editor.save_changes()
    expected = ["Person/Ann", "Person/Joe", "Places/Home"]
    assert _disk_tags(paths[1]) == expected
    assert browser.index.item_data(paths[1])[1] == expected
    assert window._sidebar_files_data() == {paths[1]: expected}

    # Rating from the Information tab.
    window._ensure_sidebar_tab(window.info_widget)
    window.update_info_widget()
    rating = window.rating_widget
    assert rating.file_paths == [paths[1]]
    rating.on_star_clicked(2)
    rating.save_rating()
    assert metadatamanager.XattrManager.get_attribute(
        paths[1], widgets.RATING_XATTR_NAME) == "4"
    assert browser.index.item_data(paths[1])[2] == 4
    browser.index.flush()
    assert {row.rating for row in browser.model.region_rows()} == {4}
    # Refreshing the rows keeps the selection.
    assert browser.selected_paths() == [paths[1]]


def test_main_menu_shows_regions_after_history(window, monkeypatch):
    menus = []

    class RecordingMenu(app.QMenu):
        """Keep the menu instead of showing it (exec would wait for a click)."""

        def exec(self, *args):
            menus.append(self)

    monkeypatch.setattr(app, "QMenu", RecordingMenu)
    window.show_main_menu()
    actions = [action for action in menus[0].actions()
               if not action.isSeparator()]
    texts = [action.text().split("\t")[0] for action in actions]
    history = texts.index(app.i18nc("@action:inmenu", "Show History"))
    regions = actions[history + 1]
    assert texts[history + 1] == app.i18nc("@action:inmenu", "Show Regions")
    # The shortcut of the tab is shown next to the text.
    assert "\t" in regions.text()

    regions.trigger()
    assert window.browse_tabs.currentWidget() is window.regions_tab


def test_library_batches_are_added_to_the_model_together(window, monkeypatch):
    """Each batch of the library walk used to reset the model."""
    browser = window.region_browser
    browser._displayed_only = False
    generation = browser._library_generation
    added = []
    monkeypatch.setattr(browser.model, "extend_scope", added.append)
    monkeypatch.setattr(browser.index, "ensure", lambda *args, **kwargs: None)

    browser._on_library_paths(["/l/a.jpg", "/l/b.jpg"], generation)
    browser._on_library_paths(["/l/b.jpg", "/l/c.jpg"], generation)
    assert added == []  # Waiting for the flush timer.
    assert browser._library_flush_timer.isActive()
    assert browser._library_paths == ["/l/a.jpg", "/l/b.jpg", "/l/c.jpg"]

    browser._on_library_scanned(generation, 3)  # The end flushes at once.
    assert added == [["/l/a.jpg", "/l/b.jpg", "/l/c.jpg"]]
    assert not browser._library_flush_timer.isActive()
    assert browser._library_flush_timer.interval() >= 1000

    # Batches of an abandoned walk are dropped.
    browser._on_library_paths(["/l/d.jpg"], generation)
    browser._drop_pending_library_paths()
    browser._flush_library_paths()
    assert added == [["/l/a.jpg", "/l/b.jpg", "/l/c.jpg"]]



def test_library_renames_do_not_search_the_list(window, monkeypatch):
    """Each rename used to look up its path in the whole library list."""
    browser = window.region_browser
    browser._displayed_only = False
    monkeypatch.setattr(browser.model, "extend_scope", lambda paths: None)
    monkeypatch.setattr(browser.index, "ensure", lambda *args, **kwargs: None)
    monkeypatch.setattr(browser.index, "rename", lambda old, new: None)
    browser._on_library_paths(["/l/a.jpg", "/l/b.jpg", "/l/c.jpg"],
                              browser._library_generation)

    class NoIndex(list):
        def index(self, *args):
            raise AssertionError("linear search")
    browser._library_paths = NoIndex(browser._library_paths)

    browser.notify_rename("/l/a.jpg", "/l/z.jpg")  # Renamed.
    browser.notify_rename("/l/b.jpg", "/l/c.jpg")  # Over another image.
    browser.notify_rename("/l/z.jpg", "/l/a.jpg")  # Renamed back.
    browser.notify_rename("/elsewhere.jpg", "/l/x.jpg")  # Not in the library.
    assert sorted(browser._library_scope_paths()) == ["/l/a.jpg", "/l/c.jpg"]
    assert browser._library_set == {"/l/a.jpg", "/l/c.jpg"}
    assert browser._scope_paths() == browser._library_scope_paths()

def test_region_view_lays_out_in_batches_without_reading_each_row(
        window, monkeypatch):
    """Grouped views size every row: tens of thousands took seconds."""
    from PySide6.QtWidgets import QListView

    browser = window.region_browser
    assert browser.view.layoutMode() == QListView.Batched
    model = browser.model
    model._rows = [model._header_row("Person/Ann")]
    model._sort_keys = [model._rows[0].sort_key]
    model._selection = RegionSelection("Face")
    reads = []
    monkeypatch.setattr(type(model), "data",
                        lambda self, *args: reads.append(args))
    delegate = browser.view.itemDelegate()
    size = delegate.sizeHint(None, model.index(0, 0))
    assert size.height() == delegate.HEADER_HEIGHT
    assert reads == []


def test_settings_rebuild_the_rows_only_when_the_regions_change(
        window, monkeypatch):
    """Every accepted settings dialog used to rebuild every row."""
    from bagheeraview.core.constants import APP_CONFIG

    browser = window.region_browser
    browser._active = True
    rebuilds, layouts = [], []
    monkeypatch.setattr(browser.model, "rebuild", lambda: rebuilds.append(1))
    monkeypatch.setattr(browser.view, "doItemsLayout",
                        lambda: layouts.append(1))
    browser._update_grid()
    layouts.clear()

    browser.on_settings_changed()  # Nothing of the regions changed.
    assert rebuilds == [] and layouts == []

    monkeypatch.setitem(APP_CONFIG, "person_tags", "People")
    browser.on_settings_changed()
    assert rebuilds == [1] and layouts == [1]

    # A new thumbnail size only lays the rows out again.
    monkeypatch.setattr(browser, "_region_size_hint", lambda: "bigger")
    browser.on_settings_changed()
    assert rebuilds == [1] and layouts == [1, 1]


def test_filter_changes_do_not_copy_the_library_scope(window, monkeypatch):
    """The filters of the current set do not change the library."""
    from bagheeraview.core import regionbrowser

    browser = window.region_browser
    browser._displayed_only = False
    browser._active = True
    settings = ((os.sep + "l",), (), False, False)
    monkeypatch.setattr(regionbrowser, "library_settings", lambda: settings)
    monkeypatch.setattr(browser, "_start_library_scan",
                        lambda new: setattr(browser, "_library_settings", new)
                        or browser._clear_library_paths())
    monkeypatch.setattr(browser.index, "rename", lambda old, new: None)
    scopes = []
    monkeypatch.setattr(browser.model, "set_scope",
                        lambda paths, update=True: scopes.append(list(paths)))

    browser.refresh_scope()  # A new library: the model scope is emptied.
    assert scopes == [[]]
    browser._library_paths = ["/l/a.jpg"]
    browser._library_set = {"/l/a.jpg"}
    browser.refresh_scope()  # A filter of the current set changed.
    assert scopes == [[]]
    browser.notify_rename("/l/a.jpg", "/l/b.jpg")
    browser.refresh_scope()
    assert scopes == [[], ["/l/b.jpg"]]


def test_hidden_regions_keep_the_tag_index(window, monkeypatch):
    """With the region page hidden its rows are not updated, but the tag
    index must follow the changes (or be built again)."""
    from bagheeraview.core import regionbrowser

    browser = window.region_browser
    browser._active = False
    calls = []
    monkeypatch.setattr(browser.model, "reconcile",
                        lambda paths: calls.append(("reconcile", paths)))
    monkeypatch.setattr(browser.model, "update_index",
                        lambda paths: calls.append(("update", paths)))
    monkeypatch.setattr(browser.model, "invalidate_index",
                        lambda: calls.append(("invalidate",)))
    browser._on_files_changed(["/a.jpg"])
    many = [f"/{i}.jpg" for i in range(regionbrowser._RECONCILE_LIMIT + 1)]
    browser._on_files_changed(many)
    assert calls == [("update", ["/a.jpg"]), ("invalidate",)]
    calls.clear()
    browser._active = True
    browser._on_files_changed(["/a.jpg"])
    assert calls == [("reconcile", ["/a.jpg"])]


def test_region_rows_reuse_the_size_of_the_layout(window, monkeypatch):
    """Each row of a grouped layout used to work out the thumbnail size."""
    browser = window.region_browser
    model = browser.model
    model._rows = [model._header_row("Person/Ann"),
                   model._header_row(None)]
    model._rows[1].kind = "region"  # Only its kind is read.
    model._sort_keys = [row.sort_key for row in model._rows]
    delegate = browser.view.itemDelegate()
    browser.view.doItemsLayout()  # Computes the size for the layout.
    size = delegate.sizeHint(None, None)
    computed = []
    monkeypatch.setattr(app.ThumbnailDelegate, "sizeHint",
                        lambda *args: computed.append(1) or size)
    assert delegate.sizeHint(None, model.index(1, 0)) == size
    assert computed == []
    browser.view.doItemsLayout()  # A new layout computes it again.
    assert computed == [1]


def test_library_flushes_wait_for_the_layout_too(window, monkeypatch):
    """Grouped layouts take longer than the model changes they follow."""
    browser = window.region_browser
    browser._displayed_only = False
    monkeypatch.setattr(browser.model, "extend_scope", lambda paths: None)
    monkeypatch.setattr(browser.view, "take_layout_ms", lambda: 900.0)
    browser._pending_library_paths = ["/l/a.jpg"]
    browser._flush_library_paths()
    assert browser._library_flush_timer.interval() == 3600
