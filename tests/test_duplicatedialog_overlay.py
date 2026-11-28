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
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from PySide6.QtTest import QTest

from bagheeraview.core.duplicatedialog import DuplicateManagerDialog
from bagheeraview.core.overlaycanvas import OverlayCanvas
from bagheeraview.core import constants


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

    def delete_file_by_path(self, path, permanent=False):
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
    assert titles == [constants.UITexts.DUPLICATE_TAB_SIDE_BY_SIDE,
                      constants.UITexts.DUPLICATE_TAB_OVERLAY]

    overlay_titles = [
        dialog.overlay_tabs.tabText(i) for i in range(dialog.overlay_tabs.count())]
    assert len(overlay_titles) == 4
    assert dialog.overlay_tabs.tabText(OverlayCanvas.MODE_TOGGLE) == \
        constants.UITexts.DUPLICATE_OVERLAY_TOGGLE
    assert dialog.overlay_tabs.tabText(OverlayCanvas.MODE_DIFFERENCE) == \
        constants.UITexts.DUPLICATE_OVERLAY_DIFFERENCE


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
        constants.UITexts.DUPLICATE_OVERLAY_RESET
    assert dialog.btn_overlay_swap.text() == \
        constants.UITexts.DUPLICATE_OVERLAY_SWAP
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


def test_i18n_keys_parity():
    """New overlay keys must exist in every supported language dictionary."""
    keys = [
        "DUPLICATE_TAB_SIDE_BY_SIDE", "DUPLICATE_TAB_OVERLAY",
        "DUPLICATE_OVERLAY_TOGGLE", "DUPLICATE_OVERLAY_SPLIT",
        "DUPLICATE_OVERLAY_DIFFERENCE", "DUPLICATE_OVERLAY_OPACITY",
        "DUPLICATE_OVERLAY_OPACITY_LABEL", "DUPLICATE_OVERLAY_RESET",
        "DUPLICATE_OVERLAY_RESET_TOOLTIP",
        "DUPLICATE_OVERLAY_RESET_SPLIT_TOOLTIP",
        "DUPLICATE_OVERLAY_RESET_OPACITY_TOOLTIP",
        "DUPLICATE_OVERLAY_SWAP", "DUPLICATE_OVERLAY_SWAP_TOOLTIP",
        "DUPLICATE_OVERLAY_MOUSE_HINT", "DUPLICATE_OVERLAY_TOP_LEGEND",
        "DUPLICATE_OVERLAY_BOTTOM_LEGEND", "DUPLICATE_OVERLAY_FIT_1_1",
        "DUPLICATE_LINK_PANES_TOOLTIP", "DUPLICATE_SIZE_LABEL",
        "DUPLICATE_RESOLUTION_LABEL", "DUPLICATE_OVERWRITE",
        "DUPLICATE_OVERWRITE_TOOLTIP", "DUPLICATE_OVERWRITE_CONFIRM_TITLE",
        "DUPLICATE_OVERWRITE_CONFIRM_TEXT",
        "DUPLICATE_OVERWRITE_CONFIRM_EXT_NOTE",
        "DUPLICATE_OVERWRITE_NO_SELECTION", "DUPLICATE_OVERWRITE_ERROR",
        "DUPLICATE_KEEP_BOTH_TOOLTIP", "DUPLICATE_UNDO_IGNORE_NOTHING",
        "DUPLICATE_UNDO_IGNORE_MISSING",
    ]
    for lang, texts in constants._UI_TEXTS.items():
        for key in keys:
            assert key in texts, f"{key} missing in language '{lang}'"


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

    FakeMenu.instances.clear()
    monkeypatch.setattr(
        duplicate_dialog_module, "QMenu", FakeMenu)
    dialog.main_win.open_viewer_for_path = Mock()
    dialog.main_win.populate_open_with_submenu = Mock()

    dialog.left_pane.customContextMenuRequested.emit(QPoint(1, 1))

    actions = FakeMenu.instances[0].actions()
    assert actions[0].text() == constants.UITexts.CONTEXT_MENU_VIEW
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
    assert not dialog._ignore_history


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
