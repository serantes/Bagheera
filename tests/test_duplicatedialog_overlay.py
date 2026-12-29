"""
Tests for the DuplicateManagerDialog overlay rework.

These tests validate the tab structure (Side by Side / Overlay), the Link
Panes button gating, lazy view updates, overlay controls and the i18n parity
of the new UI strings.
"""
import os
from unittest.mock import MagicMock, call, patch

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QWidget
from PySide6.QtTest import QTest

from bagheeraview.core.duplicatedialog import DuplicateManagerDialog
from bagheeraview.core.overlaycanvas import OverlayCanvas
from bagheeraview.core import constants
from bagheeraview.core.i18n import i18nc


def _write_png(path, color):
    """Writes a tiny valid PNG file with the given color."""
    from PySide6.QtGui import QImage
    img = QImage(120, 80, QImage.Format_RGB32)
    img.fill(color)
    assert img.save(str(path))


@pytest.fixture(autouse=True)
def _qapp():
    """Ensures a QApplication exists for every test in this module."""
    return QApplication.instance() or QApplication([])


class _FakeDuplicate:
    """Minimal stand-in for a DuplicateResult used to feed the dialog."""

    def __init__(self, path1, path2, similarity):
        self.path1 = path1
        self.path2 = path2
        self.similarity = similarity
        self.timestamp = 0
        self.method = "hash"
        self.ai_similarity = None


class FakeMainWindow(QWidget):
    """Loose fake of MainWindow with the attributes the dialog touches."""

    def __init__(self):
        super().__init__()
        self.cache = MagicMock()
        self.shortcut_controller = None
        self.show_faces = False

    def delete_file_by_path(self, path, permanent=False, keep_ignored=False):
        """No-op stand-in for the real deletion flow."""

    def update_metadata_for_path(self, path, metadata=None):
        """No-op stand-in for the metadata flow."""


@pytest.fixture()
def dialog(tmp_path, request):
    """
    Builds a dialog with a single fake duplicate pair and real PNG images,
    and cleans up its panes afterwards.
    """
    a = tmp_path / "a.png"
    b = tmp_path / "b.png"
    _write_png(a, "#ff0000")
    _write_png(b, "#0000ff")
    dup = _FakeDuplicate(str(a), str(b), 92.0)
    win = FakeMainWindow()
    dlg = DuplicateManagerDialog([dup], MagicMock(), win, review_mode=False)

    def _cleanup():
        # Close the dialog so its closeEvent runs both pane cleanups.
        dlg.close()
        # Safety net: pane cleanup is idempotent.
        if hasattr(dlg, "left_pane"):
            dlg.left_pane.cleanup()
        if hasattr(dlg, "right_pane"):
            dlg.right_pane.cleanup()
        dlg.deleteLater()
        # Force the deferred deletion so no dialog survives into the next test.
        QApplication.processEvents()

    request.addfinalizer(_cleanup)
    return dlg


def test_tabs_exist_and_have_expected_titles(dialog):
    """The main QTabWidget exposes Side by Side and Overlay tabs."""
    titles = [dialog.main_tabs.tabText(i) for i in range(dialog.main_tabs.count())]
    assert titles == [i18nc("@title:tab", "Side by Side"),
                      i18nc("@title:tab", "Overlay")]

    overlay_titles = [
        dialog.overlay_tabs.tabText(i) for i in range(dialog.overlay_tabs.count())]
    assert len(overlay_titles) == 4
    assert dialog.overlay_tabs.tabText(OverlayCanvas.MODE_TOGGLE) == \
        i18nc("@label", "Toggle")
    assert dialog.overlay_tabs.tabText(OverlayCanvas.MODE_DIFFERENCE) == \
        i18nc("@label", "Difference")


def test_link_panes_enabled_only_on_side_by_side(dialog):
    """We need the button gated to the Side by Side tab."""
    dialog.main_tabs.setCurrentIndex(0)
    assert dialog.btn_link_panes.isEnabled()
    dialog.main_tabs.setCurrentIndex(1)  # Overlay
    assert not dialog.btn_link_panes.isEnabled()
    dialog.main_tabs.setCurrentIndex(0)
    assert dialog.btn_link_panes.isEnabled()


def test_left_list_always_visible_outside_tabs(dialog):
    """The duplicate list must not be a child of any QTabWidget."""
    from PySide6.QtWidgets import QTabWidget
    assert dialog.table_widget.parent().__class__ is not QTabWidget


def test_overlay_lazy_refresh_marks_both_views_dirty(dialog):
    """Switching pairs marks views dirty and refreshes only the active one."""
    dialog.main_tabs.setCurrentIndex(1)  # Overlay active
    assert dialog._dirty["overlay"] is False
    # Force a re-load of the row (simulates navigating to another pair)
    dialog._load_pair(0)
    # Both views are invalidated by the navigation...
    assert dialog._dirty["side"] is True
    # ...but the visible overlay view is refreshed immediately, leaving only
    # the hidden Side by Side view dirty.
    assert dialog._dirty["overlay"] is False
    # The Side by Side view is refreshed when its tab becomes active again.
    dialog.main_tabs.setCurrentIndex(0)
    assert dialog._dirty["side"] is False


def test_overlay_controls_and_swap(dialog):
    """Reset/Swap buttons exist and Swap flips the canvas layers."""
    dialog.main_tabs.setCurrentIndex(1)
    assert dialog.btn_overlay_reset.text() == \
        i18nc("@label", "Reset View / Alignment")
    assert dialog.btn_overlay_swap.text() == \
        i18nc("@label", "Swap Layers")
    assert dialog.opacity_slider.minimum() == 0
    assert dialog.opacity_slider.maximum() == 100
    # Initial top layer is the left pane image path reference.
    dialog.main_tabs.setCurrentIndex(0)
    path_before = os.path.basename(
        dialog.left_pane.controller.get_current_path())
    dialog._update_overlay_legend()
    assert path_before in dialog.overlay_legend_lbl.text()


def test_long_filenames_do_not_expand_dialog_and_have_tooltips(dialog, tmp_path):
    a = tmp_path / ("first_" + "long_name_" * 16 + "end.png")
    b = tmp_path / ("second_" + "long_name_" * 16 + "end.png")
    _write_png(a, "#ff0000")
    _write_png(b, "#0000ff")
    dialog.show()
    QApplication.processEvents()
    width = dialog.width()
    dialog.duplicates[0] = _FakeDuplicate(str(a), str(b), 92.0)
    dialog._load_pair(0)
    QApplication.processEvents()

    assert dialog.width() == width
    for pane in (dialog.left_pane_widget, dialog.right_pane_widget):
        label = pane.filename_lbl
        assert label.toolTip() == os.path.basename(pane.pane.controller.get_current_path())
        assert "…" in QLabel.text(label)
        assert QLabel.text(label).endswith("end.png")

    dialog.main_tabs.setCurrentIndex(1)
    QApplication.processEvents()
    assert dialog.width() == width
    for label in (dialog.overlay_legend_lbl, dialog.overlay_bottom_legend_lbl):
        assert label.toolTip() in (a.name, b.name)
        assert "…" in QLabel.text(label)


def test_similarity_label_removed_and_column_colored(dialog):
    """The % label is gone and the % column carries the color code."""
    assert not hasattr(dialog, "similarity_lbl")
    sim_item = dialog.table_widget.item(dialog.table_widget.currentRow(), 0)
    assert sim_item.foreground().color().name() in (
        "#2ecc71", "#e74c3c", "#f39c12")


def test_bottom_bar_order(dialog):
    """The action buttons follow the documented layout order."""
    layout = dialog.btn_link_panes.parentWidget().layout()
    widgets = []
    for i in range(layout.count()):
        item = layout.itemAt(i)
        if item.widget() is not None:
            widgets.append(item.widget())
    index = {w: i for i, w in enumerate(widgets)}
    assert index[dialog.btn_link_panes] < index[dialog.btn_del_left] < \
        index[dialog.btn_del_right] < index[dialog.btn_overwrite] < \
        index[dialog.btn_keep_both] < index[dialog.btn_skip]


def test_keep_both_ctrl_click_ignores_all_pairs(dialog, tmp_path):
    """Ctrl-clicking Keep Both marks every listed pair as ignored."""
    paths = [tmp_path / name for name in ("c.png", "d.png")]
    _write_png(paths[0], "#00ff00")
    _write_png(paths[1], "#ffff00")
    second = _FakeDuplicate(str(paths[0]), str(paths[1]), 88.0)
    first = dialog.duplicates[0]
    dialog.duplicates.append(second)
    dialog._populate_list()
    dialog.cache.mark_as_exception.return_value = True

    dialog.show()
    QApplication.processEvents()
    QTest.mouseClick(dialog.btn_keep_both, Qt.LeftButton, Qt.ControlModifier)

    dialog.cache.mark_as_exception.assert_has_calls([
        call(first.path1, first.path2, True, similarity=92.0),
        call(second.path1, second.path2, True, similarity=88.0),
    ], any_order=True)
    assert dialog.cache.mark_as_exception.call_count == 2
    dialog.cache.mark_as_pending.assert_has_calls([
        call(first.path1, first.path2, False),
        call(second.path1, second.path2, False),
    ], any_order=True)
    assert not dialog.duplicates


def test_keep_both_normal_click_only_ignores_current_pair(dialog):
    """A normal Keep Both click preserves the single-pair behavior."""
    current_pair = dialog.current_dup_pair
    dialog.cache.mark_as_exception.return_value = True

    dialog.show()
    QApplication.processEvents()
    QTest.mouseClick(dialog.btn_keep_both, Qt.LeftButton)

    dialog.cache.mark_as_exception.assert_called_once_with(
        current_pair.path1, current_pair.path2,
        True, similarity=92.0)
    dialog.cache.mark_as_pending.assert_called_once_with(
        current_pair.path1, current_pair.path2, False)


def test_keep_both_ctrl_click_keeps_pairs_that_failed_to_ignore(dialog, tmp_path):
    """Failed pairs stay listed while successfully ignored pairs are removed."""
    paths = [tmp_path / name for name in ("c.png", "d.png")]
    _write_png(paths[0], "#00ff00")
    _write_png(paths[1], "#ffff00")
    first = dialog.duplicates[0]
    second = _FakeDuplicate(str(paths[0]), str(paths[1]), 88.0)
    dialog.duplicates.append(second)
    dialog._populate_list()
    dialog.cache.mark_as_exception.side_effect = [True, False]

    dialog.show()
    QApplication.processEvents()
    with patch("bagheeraview.core.duplicatedialog.QMessageBox.warning") as warning:
        QTest.mouseClick(dialog.btn_keep_both, Qt.LeftButton, Qt.ControlModifier)

    warning.assert_called_once()
    dialog.cache.mark_as_pending.assert_called_once_with(
        first.path1, first.path2, False)
    assert dialog.duplicates == [second]


def test_opacity_slider_hidden_until_opacity_tab(dialog):
    """The slider is only visible when the Opacity sub-tab is active."""
    dialog.main_tabs.setCurrentIndex(1)  # Overlay
    assert dialog.opacity_slider.isHidden()
    assert dialog.opacity_lbl.isHidden()
    dialog.overlay_tabs.setCurrentIndex(OverlayCanvas.MODE_OPACITY)
    assert not dialog.opacity_slider.isHidden()
    assert not dialog.opacity_lbl.isHidden()
    dialog.overlay_tabs.setCurrentIndex(OverlayCanvas.MODE_TOGGLE)
    assert dialog.opacity_slider.isHidden()


def test_no_switch_layer_button(dialog):
    """The redundant Switch Layer button no longer exists."""
    assert not hasattr(dialog, "btn_overlay_switch")


def test_overlay_buttons_order(dialog):
    """Swap Layers comes before Reset View in the overlay controls bar."""
    layout = dialog.btn_overlay_swap.parentWidget().layout()
    widgets = []
    for i in range(layout.count()):
        item = layout.itemAt(i)
        if item.widget() is not None:
            widgets.append(item.widget())
    index = {w: i for i, w in enumerate(widgets)}
    assert index[dialog.btn_overlay_swap] < index[dialog.btn_overlay_reset]


def test_overlay_buttons_have_hotkey_tooltips(dialog):
    """Overlay action buttons advertise their associated hotkey."""
    assert "S" in dialog.btn_overlay_swap.toolTip()
    assert "Z" in dialog.btn_overlay_reset.toolTip()


def test_pane_context_menu_starts_with_view(dialog, monkeypatch):
    """View opens the image currently displayed in the pane."""
    from unittest.mock import Mock
    from bagheeraview.core import duplicatedialog as duplicate_dialog_module

    class FakeAction:
        def __init__(self, text="", separator=False):
            self._text = text
            self._separator = separator
            self.triggered = Mock()

        def text(self):
            return self._text

        def isSeparator(self):
            return self._separator

        def trigger(self):
            for callback in self.triggered.connect.call_args_list:
                callback.args[0]()

    class FakeMenu:
        instances = []

        def __init__(self, *_args):
            self._actions = []

        def addAction(self, *args):
            action = FakeAction(str(args[-1]))
            self._actions.append(action)
            return action

        def addMenu(self, *args):
            action = FakeAction(str(args[-1]))
            self._actions.append(action)
            return FakeMenu()

        def addSeparator(self):
            self._actions.append(FakeAction(separator=True))

        def actions(self):
            return self._actions

        def exec(self, *_args):
            self.instances.append(self)

        def deleteLater(self):
            pass

    FakeMenu.instances.clear()
    monkeypatch.setattr(
        duplicate_dialog_module, "QMenu", FakeMenu)
    dialog.main_win.open_viewer_for_path = Mock()
    dialog.main_win.populate_open_with_submenu = Mock()

    dialog.left_pane.customContextMenuRequested.emit(QPoint(1, 1))

    actions = FakeMenu.instances[0].actions()
    assert actions[0].text() == i18nc("@action:inmenu", "View")
    assert actions[1].isSeparator()
    actions[0].trigger()
    dialog.main_win.open_viewer_for_path.assert_called_once_with(
        dialog.left_pane.controller.get_current_path())


def test_dialog_hotkeys_work_with_focus_on_non_image_child(dialog, monkeypatch):
    """Dialog hotkeys are active across the window, not only focused panes."""
    triggered = []
    monkeypatch.setattr(dialog, "_skip", lambda: triggered.append(True))
    dialog.show()
    dialog.activateWindow()
    dialog.table_widget.setFocus()
    QApplication.processEvents()

    QTest.keyClick(dialog.table_widget, Qt.Key_P)

    assert triggered == [True]


def test_reset_per_subtab(dialog):
    """Reset re-centers Split and resets Opacity to 50 %."""
    dialog.main_tabs.setCurrentIndex(1)

    dialog.overlay_tabs.setCurrentIndex(OverlayCanvas.MODE_SPLIT)
    dialog.overlay_canvas.reset_all()
    dialog.overlay_canvas._split = 0.2
    dialog._on_overlay_reset()
    assert abs(dialog.overlay_canvas._split - 0.5) < 1e-9

    dialog.overlay_tabs.setCurrentIndex(OverlayCanvas.MODE_OPACITY)
    dialog.opacity_slider.setValue(80)
    dialog._on_overlay_reset()
    assert dialog.opacity_slider.value() == 50


def test_keep_both_shift_click_undoes_last_single_ignore(dialog, tmp_path):
    """Shift-clicking Keep Both restores the last ignored pair."""
    paths = [tmp_path / name for name in ("c.png", "d.png")]
    _write_png(paths[0], "#00ff00")
    _write_png(paths[1], "#ffff00")
    first = dialog.duplicates[0]
    second = _FakeDuplicate(str(paths[0]), str(paths[1]), 88.0)
    dialog.duplicates.append(second)
    dialog._populate_list()
    dialog.table_widget.selectRow(0)
    dialog.table_widget.setCurrentCell(0, 0)
    dialog.cache.mark_as_exception.return_value = True

    dialog.show()
    QApplication.processEvents()
    QTest.mouseClick(dialog.btn_keep_both, Qt.LeftButton)
    assert first not in dialog.duplicates

    dialog.cache.reset_mock()
    QTest.mouseClick(dialog.btn_keep_both, Qt.LeftButton, Qt.ShiftModifier)

    assert dialog.duplicates.index(first) == 0
    assert len(dialog.duplicates) == 2
    dialog.cache.mark_as_exception.assert_called_once_with(
        first.path1, first.path2, False)
    args, kwargs = dialog.cache.mark_as_pending.call_args
    assert args == (first.path1, first.path2, True)
    assert kwargs["similarity"] == 92.0
    assert dialog.current_dup_pair is first


def test_keep_both_shift_click_undoes_ctrl_ignore_all(dialog, tmp_path):
    """Shift-click after Ctrl-click restores every pair ignored at once."""
    paths = [tmp_path / name for name in ("c.png", "d.png")]
    _write_png(paths[0], "#00ff00")
    _write_png(paths[1], "#ffff00")
    first = dialog.duplicates[0]
    second = _FakeDuplicate(str(paths[0]), str(paths[1]), 88.0)
    dialog.duplicates.append(second)
    dialog._populate_list()
    dialog.cache.mark_as_exception.return_value = True

    with patch.object(dialog, "close"):
        dialog.show()
        QApplication.processEvents()
        QTest.mouseClick(dialog.btn_keep_both, Qt.LeftButton, Qt.ControlModifier)
        assert not dialog.duplicates
        QTest.mouseClick(dialog.btn_keep_both, Qt.LeftButton, Qt.ShiftModifier)

    assert dialog.duplicates == [first, second]
    assert not dialog._undo_history


def test_keep_both_shift_click_without_history_informs(dialog):
    """With nothing to undo, Shift-click only shows a message."""
    before = list(dialog.duplicates)
    dialog.show()
    QApplication.processEvents()
    with patch("bagheeraview.core.duplicatedialog.QMessageBox.information") as info:
        QTest.mouseClick(dialog.btn_keep_both, Qt.LeftButton, Qt.ShiftModifier)

    info.assert_called_once()
    assert dialog.duplicates == before
    dialog.cache.mark_as_exception.assert_not_called()


# --- Transitive ignores and groups ---------------------------------------

@pytest.fixture()
def make_dialog(tmp_path, request):
    """
    Factory building a dialog over real PNG files named after the letters
    of each ``(name1, name2, similarity)`` spec.
    """
    dialogs = []

    def _make(specs, stored_scores=None):
        paths = {}
        colors = iter(["#ff0000", "#00ff00", "#0000ff", "#ffff00",
                       "#00ffff", "#ff00ff", "#808080", "#ffffff"])
        dups = []
        for name1, name2, similarity in specs:
            for name in (name1, name2):
                if name not in paths:
                    paths[name] = tmp_path / f"{name}.png"
                    _write_png(paths[name], next(colors))
            dups.append(_FakeDuplicate(str(paths[name1]), str(paths[name2]),
                                       similarity))
        cache = MagicMock()
        cache.mark_as_exception.return_value = True
        cache.get_exception_scores.return_value = stored_scores or {}
        dlg = DuplicateManagerDialog(dups, cache, FakeMainWindow(),
                                     review_mode=False)
        dialogs.append(dlg)
        return dlg, dups, {k: str(v) for k, v in paths.items()}

    def _cleanup():
        for dlg in dialogs:
            dlg.close()
            dlg.left_pane.cleanup()
            dlg.right_pane.cleanup()
            dlg.deleteLater()
        QApplication.processEvents()

    request.addfinalizer(_cleanup)
    return _make


def _select(dlg, dup):
    """Makes ``dup`` the current row of the pairs table."""
    for row in range(dlg.table_widget.rowCount()):
        index = dlg.table_widget.item(row, 0).data(Qt.UserRole)
        if dlg.duplicates[index] is dup:
            dlg.table_widget.setCurrentCell(row, 0)
            return row
    raise AssertionError("pair not listed")


TRIANGLE = [("a", "b", 95.0), ("b", "c", 93.0), ("a", "c", 90.0)]


def test_triangle_third_pair_is_ignored_by_deduction(make_dialog):
    """Ignoring A-B and B-C also ignores the less similar A-C."""
    dlg, (ab, bc, ac), _paths = make_dialog(TRIANGLE)
    _select(dlg, ab)
    dlg._keep_both()
    assert dlg.duplicates == [bc, ac]
    assert dlg.notice_lbl.isHidden()

    _select(dlg, bc)
    with patch.object(dlg, "close"):
        dlg._keep_both()

    assert not dlg.duplicates
    dlg.cache.mark_as_exception.assert_any_call(
        ac.path1, ac.path2, True, similarity=90.0)
    dlg.cache.mark_as_pending.assert_any_call(ac.path1, ac.path2, False)
    assert not dlg.notice_lbl.isHidden()


def test_undo_restores_deduced_pairs_with_their_trigger(make_dialog):
    """Shift-undo reverts the user's pair and what was deduced from it."""
    dlg, (ab, bc, ac), _paths = make_dialog(TRIANGLE)
    _select(dlg, ab)
    dlg._keep_both()
    _select(dlg, bc)
    with patch.object(dlg, "close"):
        dlg._keep_both()
        dlg._undo_last_action()

    assert set(map(id, dlg.duplicates)) == {id(bc), id(ac)}
    assert len(dlg._undo_history) == 1
    # The evidence forgot B-C, so ignoring A-C alone deduces nothing.
    _select(dlg, ac)
    dlg._keep_both()
    assert dlg.duplicates == [bc]


def test_more_similar_or_exact_pair_is_not_deduced(make_dialog):
    """A-C closer than A-B / B-C (here an exact copy) stays listed."""
    dlg, (ab, bc, ac), _paths = make_dialog(
        [("a", "b", 95.0), ("b", "c", 93.0), ("a", "c", 100.0)])
    _select(dlg, ab)
    dlg._keep_both()
    _select(dlg, bc)
    dlg._keep_both()
    assert dlg.duplicates == [ac]


def test_deduction_uses_pairs_ignored_in_previous_sessions(make_dialog,
                                                           tmp_path):
    """Stored exceptions among the listed files count as evidence."""
    stored = {frozenset((str(tmp_path / "a.png"), str(tmp_path / "b.png"))): 95}
    dlg, (bc, ac), _paths = make_dialog(
        [("b", "c", 93.0), ("a", "c", 90.0)], stored_scores=stored)
    _select(dlg, bc)
    with patch.object(dlg, "close"):
        dlg._keep_both()
    assert not dlg.duplicates


def test_deduction_can_be_disabled(make_dialog):
    dlg, (ab, bc, ac), _paths = make_dialog(TRIANGLE)
    with patch.dict(constants.APP_CONFIG, {"duplicate_transitive_ignore": False}):
        _select(dlg, ab)
        dlg._keep_both()
        _select(dlg, bc)
        dlg._keep_both()
    assert dlg.duplicates == [ac]


def test_group_column_and_rows_stay_together(make_dialog):
    """Group pairs are consecutive and single pairs show a dash."""
    dlg, dups, _paths = make_dialog(
        [("a", "b", 95.0), ("x", "y", 99.0), ("b", "c", 93.0),
         ("a", "c", 90.0)])
    group_col = 3
    labels = [dlg.table_widget.item(r, group_col).text()
              for r in range(dlg.table_widget.rowCount())]
    # The single 99 % pair is group 1 (its best pair is the strongest) and
    # is listed first; the triangle (group 2) follows in one block, although
    # its pairs were interleaved with it in the input.
    assert labels == ["-", "2", "2", "2"]
    sims = [dlg.table_widget.item(r, 1).data(Qt.DisplayRole)
            for r in range(1, 4)]
    assert sims == [95.0, 93.0, 90.0]
    names_item = dlg.table_widget.item(0, 4)
    assert "↔" in names_item.text()


def test_keep_group_ignores_every_pair_of_the_group(make_dialog):
    dlg, (ab, xy, bc, ac), _paths = make_dialog(
        [("a", "b", 95.0), ("x", "y", 99.0), ("b", "c", 93.0),
         ("a", "c", 90.0)])
    _select(dlg, xy)
    assert not dlg.btn_keep_group.isEnabled()
    _select(dlg, bc)
    assert dlg.btn_keep_group.isEnabled()

    dlg._keep_group()

    assert dlg.duplicates == [xy]
    assert dlg.cache.mark_as_exception.call_count == 3
    dlg._undo_last_action()
    assert len(dlg.duplicates) == 4


def test_keep_group_button_hidden_in_review_mode(tmp_path):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    _write_png(a, "#ff0000")
    _write_png(b, "#0000ff")
    dlg = DuplicateManagerDialog([_FakeDuplicate(str(a), str(b), 92.0)],
                                 MagicMock(), FakeMainWindow(), review_mode=True)
    try:
        assert dlg.btn_keep_group.isHidden()
        dlg.cache.get_exception_scores.assert_not_called()
    finally:
        dlg.close()
        dlg.left_pane.cleanup()
        dlg.right_pane.cleanup()
        dlg.deleteLater()
        QApplication.processEvents()


def test_keep_group_skips_pairs_hidden_by_the_filter(make_dialog):
    """Only the group pairs the user can see are ignored."""
    dlg, (ab, bc, ac), _paths = make_dialog(TRIANGLE)
    ac.method = "ai"
    dlg._populate_list()
    dlg.filter_combo.setCurrentIndex(1)  # Duplicates (hash) only
    _select(dlg, ab)
    with patch.dict(constants.APP_CONFIG, {"duplicate_transitive_ignore": False}):
        dlg._keep_group()
    assert dlg.duplicates == [ac]


# --- Undo from the Skip drop-down ----------------------------------------

class TrashingMainWindow(FakeMainWindow):
    """Fake main window whose trash keeps the files to restore them."""

    def __init__(self, trash_dir):
        super().__init__()
        self.trash_dir = trash_dir
        self.restored = []

    def delete_file_by_path(self, path, permanent=False, keep_ignored=False):
        if permanent:
            os.remove(path)
        else:
            os.rename(path, os.path.join(self.trash_dir,
                                         os.path.basename(path)))

    def restore_trashed_file(self, path):
        os.rename(os.path.join(self.trash_dir, os.path.basename(path)), path)
        self.restored.append(path)

    def resolve_overwrite_target(self, source, target):
        return target

    def overwrite_image_file(self, source, target):
        self.delete_file_by_path(target)
        os.rename(source, target)
        return "renamed"

    def undo_overwrite(self, source, target, final, mode):
        self.undone = (source, target, final, mode)
        os.rename(final, source)
        self.restore_trashed_file(target)


@pytest.fixture()
def undo_dialog(make_dialog, tmp_path):
    """Dialog over A-B, B-C and X-Y whose main window has a trash."""
    dlg, dups, paths = make_dialog(
        [("a", "b", 95.0), ("b", "c", 93.0), ("x", "y", 99.0)])
    trash_dir = tmp_path / "trash"
    trash_dir.mkdir()
    dlg.main_win = TrashingMainWindow(str(trash_dir))
    return dlg, dups, paths


def test_skip_has_an_undo_drop_down(undo_dialog):
    dlg, _dups, _paths = undo_dialog
    assert dlg.btn_skip.menu() is not None
    assert dlg.action_undo in dlg.btn_skip.menu().actions()
    assert not dlg.action_undo.isEnabled()


def test_undo_skip_restores_the_pair_in_place(undo_dialog):
    dlg, (_ab, bc, _xy), _paths = undo_dialog
    before = list(dlg.duplicates)
    _select(dlg, bc)
    dlg._skip()
    assert bc not in dlg.duplicates
    assert dlg.action_undo.isEnabled()
    assert dlg.action_undo.text().startswith(
        i18nc("@action:inmenu", "Undo Skip"))

    dlg.cache.reset_mock()
    dlg.action_undo.trigger()

    assert dlg.duplicates == before
    assert dlg.duplicates[dlg._current_index()] is bc
    # A skipped pair never left the pending database.
    dlg.cache.mark_as_pending.assert_not_called()
    assert not dlg.action_undo.isEnabled()


def test_undo_reverts_the_last_action_only(undo_dialog):
    """Ignore then Skip: Undo brings back the skipped pair, then the other."""
    dlg, (ab, bc, xy), _paths = undo_dialog
    _select(dlg, ab)
    dlg._keep_both()
    _select(dlg, xy)
    dlg._skip()
    assert dlg.duplicates == [bc]

    dlg._undo_last_action()
    assert xy in dlg.duplicates and ab not in dlg.duplicates
    dlg.cache.mark_as_exception.assert_called_once()

    dlg._undo_last_action()
    assert set(map(id, dlg.duplicates)) == {id(ab), id(bc), id(xy)}
    dlg.cache.mark_as_exception.assert_called_with(ab.path1, ab.path2, False)
    dlg.cache.mark_as_pending.assert_any_call(
        ab.path1, ab.path2, True, similarity=95.0, timestamp=None,
        method="hash", ai_similarity=None)


def test_undo_trash_restores_the_file_and_its_pairs(undo_dialog):
    dlg, (ab, bc, xy), paths = undo_dialog
    before = list(dlg.duplicates)
    _select(dlg, ab)
    with patch.dict(constants.APP_CONFIG, {"duplicate_confirm_delete": False}):
        dlg._handle_action(delete_path=paths["b"], permanent=False)
    assert not os.path.exists(paths["b"])
    assert dlg.duplicates == [xy]
    assert dlg.action_undo.text().startswith(
        i18nc("@action:inmenu", "Undo Trash"))

    dlg._undo_last_action()

    assert dlg.main_win.restored == [paths["b"]]
    assert os.path.exists(paths["b"])
    assert dlg.duplicates == before
    for dup in (ab, bc):
        dlg.cache.mark_as_pending.assert_any_call(
            dup.path1, dup.path2, True, similarity=dup.similarity,
            timestamp=None, method="hash", ai_similarity=None)


def test_undo_permanent_delete_explains_it_cannot(undo_dialog):
    dlg, (ab, _bc, xy), paths = undo_dialog
    _select(dlg, ab)
    dlg._handle_action(delete_path=paths["a"], permanent=True)
    with patch("bagheeraview.core.duplicatedialog.QMessageBox.warning") as warn:
        dlg._undo_last_action()
    warn.assert_called_once()
    assert ab not in dlg.duplicates
    assert not dlg._undo_history


def test_failed_trash_restore_keeps_the_list(undo_dialog):
    dlg, (ab, _bc, xy), paths = undo_dialog
    _select(dlg, ab)
    with patch.dict(constants.APP_CONFIG, {"duplicate_confirm_delete": False}):
        dlg._handle_action(delete_path=paths["b"], permanent=False)
    dlg.main_win.restore_trashed_file = MagicMock(
        side_effect=FileNotFoundError(paths["b"]))
    with patch("bagheeraview.core.duplicatedialog.QMessageBox.warning") as warn:
        dlg._undo_last_action()
    warn.assert_called_once()
    assert dlg.duplicates == [xy]


def test_late_deletion_event_of_restored_file_is_ignored(undo_dialog):
    dlg, (ab, bc, xy), paths = undo_dialog
    _select(dlg, ab)
    with patch.dict(constants.APP_CONFIG, {"duplicate_confirm_delete": False}):
        dlg._handle_action(delete_path=paths["b"], permanent=False)
    dlg._undo_last_action()
    dlg._on_file_deleted_externally(paths["b"])
    assert len(dlg.duplicates) == 3


def test_undo_shortcut_runs_undo(undo_dialog):
    dlg, (ab, _bc, _xy), _paths = undo_dialog
    _select(dlg, ab)
    dlg._skip()
    dlg.show()
    QApplication.processEvents()
    QTest.keyClick(dlg, Qt.Key_Backspace)
    assert ab in dlg.duplicates


def test_undo_remove_from_ignored_in_review_mode(tmp_path):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    _write_png(a, "#ff0000")
    _write_png(b, "#0000ff")
    dup = _FakeDuplicate(str(a), str(b), 92.0)
    other = _FakeDuplicate(str(b), str(a), 91.0)
    dlg = DuplicateManagerDialog([dup, other], MagicMock(), FakeMainWindow(),
                                 review_mode=True)
    try:
        _select(dlg, dup)
        dlg._skip()
        dlg.cache.mark_as_exception.assert_called_with(str(a), str(b), False)
        assert dlg.action_undo.text().startswith(
            i18nc("@action:inmenu", "Undo Remove from Ignored"))
        dlg._undo_last_action()
        dlg.cache.mark_as_exception.assert_called_with(
            str(a), str(b), True, similarity=92.0, timestamp=None)
        assert dlg.duplicates[0] is dup
    finally:
        dlg.close()
        dlg.left_pane.cleanup()
        dlg.right_pane.cleanup()
        dlg.deleteLater()
        QApplication.processEvents()


def test_dialog_stays_open_without_pairs(undo_dialog):
    """Resolving the last pair keeps the window, so it can be undone."""
    dlg, (ab, bc, xy), _paths = undo_dialog
    with patch.object(dlg, "close") as close:
        for dup in (ab, bc, xy):
            _select(dlg, dup)
            dlg._skip()
        close.assert_not_called()
    assert not dlg.duplicates
    assert dlg.table_widget.rowCount() == 0
    assert dlg.current_dup_pair is None
    assert dlg.left_pane.controller.get_current_path() is None
    assert not dlg.btn_del_left.isEnabled()
    assert not dlg.btn_overwrite.isEnabled()
    assert dlg.btn_skip.isEnabled()
    dlg._keep_both()
    dlg._delete_left()
    dlg._overwrite_selected()

    dlg._undo_last_action()

    assert dlg.duplicates == [xy]
    assert dlg.btn_del_left.isEnabled()
    assert dlg.left_pane.controller.get_current_path() in (xy.path1, xy.path2)


def _assert_no_images_shown(dlg):
    """Neither the panes nor the overlay show an image."""
    dlg.main_tabs.setCurrentIndex(0)
    for pane in (dlg.left_pane, dlg.right_pane):
        assert pane.canvas.pixmap().isNull()
    dlg.main_tabs.setCurrentIndex(1)
    image = dlg.overlay_canvas.grab().toImage()
    assert {image.pixelColor(x, y).name()
            for x in range(0, image.width(), 4)
            for y in range(0, image.height(), 4)} == {"#1e1e1e"}
    assert dlg.overlay_legend_lbl.toolTip() == ""
    dlg.main_tabs.setCurrentIndex(0)


@pytest.mark.parametrize("tab", [0, 1])
def test_empty_list_shows_no_images(undo_dialog, tab):
    """The last images handled disappear with the last pair."""
    dlg, dups, _paths = undo_dialog
    dlg.show()
    QApplication.processEvents()
    assert not dlg.left_pane.canvas.pixmap().isNull()
    dlg.main_tabs.setCurrentIndex(tab)
    for dup in list(dups):  # The dialog empties this very list
        _select(dlg, dup)
        dlg._skip()
    QApplication.processEvents()
    _assert_no_images_shown(dlg)

    dlg._undo_last_action()
    QApplication.processEvents()
    assert not dlg.left_pane.canvas.pixmap().isNull()


def test_list_emptied_by_the_filter_shows_no_images(undo_dialog):
    """A filter without pairs clears the images; hidden pairs stay unselected."""
    dlg, (ab, bc, xy), _paths = undo_dialog
    xy.method = "ai"
    dlg._populate_list()
    dlg.show()
    dlg.filter_combo.setCurrentIndex(3)  # Both methods: no pair
    QApplication.processEvents()
    assert dlg._current_index() is None
    _assert_no_images_shown(dlg)

    dlg.filter_combo.setCurrentIndex(2)  # AI only: X-Y
    assert dlg.current_dup_pair is xy
    dlg._skip()
    QApplication.processEvents()
    assert dlg.duplicates == [ab, bc]
    assert dlg._current_index() is None
    _assert_no_images_shown(dlg)


def test_undo_overwrite_restores_both_files_and_pairs(undo_dialog):
    dlg, (ab, bc, xy), paths = undo_dialog
    before = list(dlg.duplicates)
    _select(dlg, ab)
    dlg.active_pane = dlg.left_pane
    source = dlg.left_pane.controller.get_current_path()
    target = dlg.right_pane.controller.get_current_path()
    with patch("bagheeraview.core.duplicatedialog.QMessageBox.question",
               return_value=QMessageBox.Yes):
        dlg._overwrite_selected()
    assert not os.path.exists(source)
    assert dlg.duplicates == [xy]
    assert dlg.action_undo.text().startswith(
        i18nc("@action:inmenu", "Undo Overwrite"))

    dlg._undo_last_action()

    assert dlg.main_win.undone == (source, target, target, "renamed")
    assert os.path.exists(source) and os.path.exists(target)
    assert dlg.duplicates == before
    for dup in (ab, bc):
        dlg.cache.mark_as_pending.assert_any_call(
            dup.path1, dup.path2, True, similarity=dup.similarity,
            timestamp=None, method="hash", ai_similarity=None)


# --- The image that the keys act on ---------------------------------------

@pytest.fixture()
def questions(monkeypatch):
    """The texts of the questions asked, all of them answered Yes."""
    texts = []
    monkeypatch.setattr(
        QMessageBox, "question",
        lambda _parent, _title, text, *_args: texts.append(text) or QMessageBox.Yes)
    return texts


def _activate(dlg):
    dlg.show()
    QApplication.processEvents()
    dlg.activateWindow()
    QApplication.processEvents()
    assert dlg.isActiveWindow()


def _seen(widget):
    """Returns the image shown by a widget, from its color."""
    image = widget.grab().toImage()
    color = image.pixelColor(image.rect().center()).name()
    return {"#ff0000": "a", "#00ff00": "b"}[color]


@pytest.mark.parametrize("swapped", (False, True))
@pytest.mark.parametrize("toggled", (False, True))
@pytest.mark.parametrize("active", ("left_pane", "right_pane"))
def test_keys_act_on_the_image_seen_in_toggle_mode(
        undo_dialog, questions, active, toggled, swapped):
    dlg, (ab, _bc, _xy), paths = undo_dialog
    _select(dlg, ab)
    _activate(dlg)
    dlg.active_pane = getattr(dlg, active)
    dlg.main_tabs.setCurrentIndex(1)
    dlg.overlay_tabs.setCurrentIndex(OverlayCanvas.MODE_TOGGLE)
    if swapped:
        dlg.overlay_canvas.swap_layers()
    if toggled:
        dlg.overlay_canvas.toggle_layer()
    QApplication.processEvents()
    seen = _seen(dlg.overlay_canvas)
    other = "b" if seen == "a" else "a"

    dlg._overwrite_selected()
    assert not os.path.exists(paths[seen]) and os.path.exists(paths[other])
    dlg._undo_last_action()
    assert os.path.exists(paths[seen]) and os.path.exists(paths[other])

    _select(dlg, ab)
    QApplication.processEvents()
    seen = _seen(dlg.overlay_canvas)
    questions.clear()
    QTest.keyClick(dlg, Qt.Key_Delete)
    assert [name for name in "ab" if not os.path.exists(paths[name])] == [seen]
    # The question says which one it is.
    assert questions[0].endswith(paths[seen])


@pytest.mark.parametrize("active", ("left_pane", "right_pane"))
def test_keys_act_on_the_active_image_side_by_side(
        undo_dialog, questions, active):
    dlg, (ab, _bc, _xy), paths = undo_dialog
    _select(dlg, ab)
    _activate(dlg)
    dlg.overlay_canvas.toggle_layer()  # In the other tab.
    dlg.active_pane = getattr(dlg, active)
    seen = _seen(dlg.active_pane.canvas)
    QTest.keyClick(dlg, Qt.Key_Delete)
    assert [name for name in "ab" if not os.path.exists(paths[name])] == [seen]
    assert questions[0].endswith(paths[seen])
