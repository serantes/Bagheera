"""
Image Comparison Dialog Module for Bagheera.

This module implements the ImageCompareDialog, which compares any two images
with the tools of the duplicate manager: side by side and overlay views,
trash and overwrite.

Classes:
    ImageCompareDialog: Dialog to compare two images chosen by the user.
"""
import os
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QToolButton
from .duplicatecache import DuplicateResult
from .duplicatedialog import DuplicateManagerDialog
from .i18n import i18nc


class ImageCompareDialog(DuplicateManagerDialog):
    """
    A duplicate manager for a single pair of images chosen by the user.

    The pairs table still holds the pair, as the actions work on its current
    row, but it is hidden along with the rest of the left panel. The actions
    that review a list of duplicates (Keep Both, Keep Group and Skip) are not
    available, and the Skip button becomes Undo.

    The images may not have been detected as duplicates, so the pair is only
    stored as pending or ignored again by Undo if it was before.
    """

    def __init__(self, path1, path2, duplicate_cache, main_win):
        """
        Initializes the ImageCompareDialog.

        Args:
            path1 (str): Path of the first image.
            path2 (str): Path of the second image.
            duplicate_cache (DuplicateCache): The persistent hash/exception cache.
            main_win (MainWindow): Reference to the main application window.
        """
        path1, path2 = os.path.abspath(path1), os.path.abspath(path2)
        pending, ignored = duplicate_cache.get_stored_pair(path1, path2)
        pair = (pending or ignored
                or DuplicateResult(path1, path2, None, False, None, None))
        # The stored paths may be outdated.
        super().__init__([pair._replace(path1=path1, path2=path2)],
                         duplicate_cache, main_win)
        self._stored_pending = pending
        self._stored_ignored = ignored
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle(i18nc("@title:window", "Compare Images"))

    def _setup_ui(self):
        """Adapts the user interface of the duplicate manager to one pair."""
        super()._setup_ui()
        self.left_panel.hide()
        self.btn_keep_both.hide()
        self.btn_keep_group.hide()

        self.btn_skip.setMenu(None)
        self.btn_skip.setPopupMode(QToolButton.DelayedPopup)
        self.btn_skip.setIcon(QIcon.fromTheme("edit-undo"))
        self.btn_skip.clicked.disconnect(self._skip)
        self.btn_skip.clicked.connect(self._undo_last_action)
        self._set_button_shortcut_tooltip(
            self.btn_skip, i18nc("@action:inmenu", "Undo"), "dup_undo")

    def _update_undo_action(self):
        """Shows on the button the action that Undo would revert."""
        super()._update_undo_action()
        self.btn_skip.setText(self.action_undo.text().partition("\t")[0])
        self.btn_skip.setEnabled(self.action_undo.isEnabled())

    def _load_ignored_evidence(self):
        """No-op: there are no other pairs to deduce ignores for."""

    def _skip(self):
        """No-op: there is no next pair to skip to."""

    def _keep_both(self):
        """No-op: the pair is compared, not reviewed as a duplicate."""

    def _keep_group(self):
        """No-op: a single pair has no group."""

    def _restore_pending(self, dup):
        """
        Stores the pair again as it was when the dialog opened.

        Args:
            dup (DuplicateResult): The pair, with its current paths.
        """
        if self._stored_pending is not None:
            super()._restore_pending(dup)
        if self._stored_ignored is not None:
            self.cache.mark_as_exception(
                dup.path1, dup.path2, True,
                similarity=self._stored_ignored.similarity,
                timestamp=self._stored_ignored.timestamp)
